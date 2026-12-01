# AgonUp backoffice and mobile API: security and bug review

- **Repository:** `qrsimpleinc/agonup-backoffice`, commit `ef51230` ("Initial commit").
- **Dates:** 4–6 November 2026.
- **Method:** code reading of the whole application, then running it. Your test suite and our proof tests ran in Docker (PHP 8.4, MySQL 8.4, seed data only; no production data or credentials), plus `composer audit` and `npm audit`.
- **Result of your own suite:** 174/174 tests pass, and the 4 concurrency tests pass with real parallel processes.

## Summary

The codebase is in good shape for its stage. Tenant checks on writes, the quota transaction (row lock, idempotency key, unique constraint), token handling, legacy password upgrade, rate limits, CSP and CSV export are done well. We found no SQL injection and no committed secret.

The issues are mostly at the edges: media upload and processing, one tenant leak on read-only pages, the legacy import, and a few authentication details.

| Severity | Count | IDs |
|---|---|---|
| High | 4 | C1, C2, C3, C4 |
| Medium | 11 | T1–T10, T13 |
| Low | 12 | T11, T12, L1–L10 |
| Dependency | 1 | `symfony/mime` CVE-2026-45070 |

Fix first: **C4** (before any legacy import), **C1–C3** (before the media pipeline goes live), **T1** (cross-client data leak), **T9** (revocation), **T13**, and the `symfony/mime` update.

## How to reproduce

Every finding marked "test" has a proof test in `tests/Feature/Review/` (6 files, 32 tests, sent with this report). The convention:

- A proof test **passes while the problem exists**.
- When you fix the problem, its test fails. Invert the assertion and keep it as a regression test.

```bash
php artisan test tests/Feature/Review          # 32 passed today
```

The tests use only factories and in-memory fixtures. The legacy-import test uses an in-memory SQLite connection, so it never touches a real legacy database.

## High

### C1. Unchecked video when `MEDIA_PROCESSING` is off (test)

- **Where:** `config/media.php:6` (default `false`), `app/Domain/Media/MediaProcessor.php:28-32`.
- **Problem:** with processing off, any storage key under the user's own prefix is marked `usable` immediately. Nothing checks that the file exists or is a video.
- **Impact:** a submission can point at a missing file and still consume Arena quota. The RUNBOOK says to enable processing in production, but the production notes in `.env.example` do not.
- **Fix:** fail closed. In production, refuse to boot with processing off, or at least check that the object exists and has a video MIME type before marking it usable.

### C2. First `items/join` fails when `MEDIA_PROCESSING` is on (test)

- **Where:** `app/Http/Controllers/Api/Legacy/ItemsController.php:159-168` and `:192-203`, `app/Domain/Submissions/AcceptSubmission.php:119`.
- **Problem:** the video is registered as `pending` at `join` time and processed asynchronously, so `AcceptSubmission` returns `VIDEO_NOT_USABLE`. The installed apps cannot be changed, so users will see an error on their first try. No API test covers the `pending` state.
- **Opposite problem:** `items/post` and `V2/publisher/createChallenge` publish a challenge without checking that its video is usable (`CreateIndependentChallenge.php:29-35`), so a broken video reaches the feed.
- **Fix:** accept a `pending` video at `join` (reserve the quota, publish when processing succeeds, release the quota if it fails), and apply the same rule to challenge creation.

### C3. Direct S3 upload has no size or type limit (test)

- **Where:** `app/Http/Controllers/Api/Legacy/SocialController.php:185` (presigned PUT); `app/Domain/Media/MediaProcessor.php:63`.
- **Problem:** the presigned PUT does not bind Content-Type or length. The worker then downloads the whole object before checking duration.
- **Impact:** storage cost, a full worker disk, and arbitrary content in the bucket.
- **Fix:** use a presigned POST with `content-length-range` and a `Content-Type` condition. In the worker, `HEAD` the object and refuse anything over the limit before downloading.

### C4. `legacy:import` overwrites existing accounts with the same id (test)

- **Where:** `app/Domain/Legacy/ImportLegacy.php`, users step: `updateOrInsert(['id' => $id], …)`.
- **Problem:** legacy ids are kept, so legacy user *N* overwrites whichever new account already has id *N*. Its email, password hash and username are replaced, while `staff_assignments` and memberships still point at that id.
- **Why it is likely to happen:** per the RUNBOOK the import runs at cutover. By then staff and client accounts exist, because the Arenas are recreated in the backoffice first. New ids start at 1, so they overlap legacy ids.
- **Proof:** after an import, an ordinary app user signs in to the backoffice with their old app password and opens `/admin`. The real staff member is locked out. The import reports nothing.
- **Fix:** never update a row the import did not create. Either mark imported rows, or stop with an error when the id exists and is not a previous import. Alternatively, move the `users` auto-increment past the largest legacy id before any backoffice account is created.

## Medium

### T1. Cross-client data through `?arena=` (test)

- **Where:**
  - `resources/views/pages/client/⚡ai.blade.php:73,79`
  - `⚡analytics.blade.php:59,99`
  - `⚡submissions.blade.php:95`
  - `⚡report.blade.php:45`
- **Problem:** these pages load the Arena, its cycles and its challenge titles by id without checking the current organization. Arena ids are sequential.
- **Impact:** a client can read another client's cycle list and dates, and challenge titles, including unpublished drafts. This contradicts spec §11.
- **Fix:** resolve the Arena through `$organization->arenas()` and return 404 otherwise.

### T2. Email lookup reveals accounts (test)

- **Where:** `app/Support/FindsUsers.php:14`, used in `client/challenges/⚡form.blade.php:120`.
- **Problem:** a client member can check whether an email has an AgonUp account and get its username. Changing the component's `allowedIds` returns any username.
- **Fix:** do not reveal whether an account exists (invite by email instead). Keep the id list server-side.

### T3. Votes are easy to inflate (test)

- **Where:** `app/Http/Controllers/Api/Legacy/UserController.php:39-59`.
- **Problem:** registration needs no email verification and is limited only to 10 per minute per IP, and a like is a vote.
- **Fix:** require a verified email before a like counts as a vote. Prize rankings are an obvious target.

### T4. Expensive public endpoints (test)

- **Where:** `/V2/discovery` has no throttle (`routes/legacy-api.php:26`), and the feed runs about 5 queries per item (`app/Support/Legacy/Presenter.php:72-99`).
- **Measured:** one page costs 253 queries for a guest and 507 when signed in. This is a cheap denial-of-service lever.
- **Fix:** throttle the endpoint, eager-load the relations, and cap `pageSize`.

### T5. ffmpeg/ffprobe on user files without format or protocol limits

- **Where:** `app/Domain/Media/FfmpegTools.php:11,29`.
- **Problem:** this is a known class of issue: for example, an HLS playlist can make ffmpeg read local files or fetch URLs. We did not try to exploit it.
- **Fix:** add `-protocol_whitelist file`, force `-f mov,mp4,m4a,3gp`, and run ffmpeg in a sandbox with no network.

### T6. AI worker output and stuck rows (test)

- **Where:** `app/Domain/Ai/ClaudeVisionAnalyzer.php:54-63`, `ProcessAnalyses.php:31`, `ManageAnalyses.php:63`.
- **Unvalidated output:** model output is stored as returned. Text in a user's video can steer the model (prompt injection), and the result appears on client dashboards.
- **Stuck rows:** a row left in `processing` by a crashed worker is never retried, and the retry button only accepts `failed` rows.
- **Fix:**
  - Validate each module's attributes against a fixed schema (enums for `setting`, `context` and `participation`; short strings for brands and activity).
  - Re-queue `processing` rows whose `updated_at` is older than a timeout.

  Our AI service does both on its side.

### T7. Private challenges created from the app cannot be joined (test)

- **Where:** `CreateIndependentChallenge.php:31`.
- **Problem:** `private=true` creates a `restricted` challenge with an empty allow-list, and no API adds people to it. The `code` type can only be validated; nothing creates a code.

### T8. JWTs survive a password change or reset (test)

- **Where:** `UserController.php:127`, `app/Domain/Auth/PasswordRecovery.php:48`, `config/api.php:8`.
- **Problem:** a leaked token stays valid for 6 hours after the password changes. `JWT_SECRET` defaults to `APP_KEY`.
- **Fix:** put a password version or `password_changed_at` in the token and check it. Require a separate `JWT_SECRET`.

### T9. Revocation is not immediate on open pages (test)

- **Where:** `bootstrap/app.php:36-41`.
- **Problem:** `staff`, `staff.2fa` and `org` are not Livewire persistent middleware, so they do not run on `/livewire/update`. A revoked member or staff user keeps reading, and for example exporting CSV, from an open tab. Writes stay blocked because the domain layer re-checks.
- **Fix:** register the three middleware as persistent. We verified that this patch makes the revoked user get 403/404 on the next request while active users are unaffected.

### T10. Login credentials accepted on the query string

- **Where:** `UserController.php:25-29` (`$request->input()` reads the query string too).
- **Problem:** the old apps send `email` and `pass` this way, so it cannot be removed yet. The password then appears in ALB, CloudFront or nginx access logs.
- **Fix:** strip or skip logging of query strings for `/user/login`, `recoverpass` and `join` at the infrastructure level, and accept credentials only in the body for new clients.

### T13. 2FA recovery codes shown without re-entering the password (test)

- **Where:** `resources/views/pages/⚡security.blade.php` (`with()` returns `recoveryCodes()`; `regenerate()` has no check).
- **Problem:** every visit to `/security` prints the codes. Fortify's own endpoint for the same data requires password confirmation (423 in the test).
- **Impact:** anyone holding a session (an unlocked machine, a stolen cookie) gets a permanent way around 2FA.
- **Fix:** show the codes only right after they are generated, and put the page behind `password.confirm`.

## Low

| ID | Issue | Where |
|---|---|---|
| T11 | Challenge access codes are stored as unsalted SHA-256, so short codes are reversible if the database leaks. When code creation is added, use long random codes or an HMAC with a secret, and throttle validation | `V2Controller.php:119` |
| T12 | Presigned URLs are signed with a long-lived IAM user key. Use an IAM role (temporary STS credentials) in production, as your own production notes say | `config/filesystems.php:58-70` |
| L1 | `totalParticipants` is capped at 50 because it counts a `limit(50)` list (test) | `Presenter.php:75` |
| L2 | A malformed `finishDate` returns 500 instead of 400 (test) | `V2Controller.php:134` |
| L3 | Invitation page: `accept()` while signed out returns 500, and `url.intended` becomes `/livewire/update` (test) | `auth/⚡invitation.blade.php:38,70` |
| L4 | File extension taken from the user's file name, for videos and for Arena logo/cover images. A polyglot image named `.html` would be served as HTML from a public disk. Derive the extension from the MIME type | `client/challenges/⚡form.blade.php:147`, `client/arenas/⚡show.blade.php:88` |
| L5 | Feed participants are not filtered by blocks, while `feedParent` is (test) | `Presenter.php:75` |
| L6 | `itemsRepor/post` accepts the id of a draft challenge (test) | `ItemsController.php:339` |
| L7 | `topCreators` counts hidden, removed and suspended challenges (test) | `V2Controller.php:84` |
| L8 | Sponsor and external links accept `javascript:`, because `FILTER_VALIDATE_URL` does not restrict the scheme. Nothing renders them as links yet. Allow only `http` and `https` (test) | `ManageArenas.php:57-60`, `PublishChallenge.php:71` |
| L9 | `Insights::distribution` silently stops at 20,000 videos (`limit(20000)`), so the denominator and percentages are wrong above that | `app/Domain/Ai/Insights.php` |
| L10 | Livewire temporary uploads: any file up to 512 MB, local disk unless `LIVEWIRE_TEMPORARY_FILE_UPLOAD_DISK` is set, and `svg` in `preview_mimes`. Drop `svg`, lower the global limit, and require the variable in production | `config/livewire.php:131-145` |

## Dependencies

- **`composer audit`:** `symfony/mime` 8.1.7 is affected by CVE-2026-45070 (email header injection). The app sends password-reset and invitation emails, so update it to 8.1.10 or later with `composer update symfony/mime`.
- **`npm audit`:** no vulnerabilities.

## Checked and fine

- **Tenant isolation on writes:** every client write re-checks access in the domain layer (`WorkspaceAccess::authorize`, `Gate`) and looks records up within the organization.
- **Quota:** the cycle row is locked (`lockForUpdate`), `request_key` makes requests idempotent, and a unique constraint is the last guard. Capacity changes, usage corrections and cycle expiry follow the same pattern. Expiry runs every minute and is safe to repeat.
- **Tokens:** invitation and reset tokens are stored as SHA-256 hashes and expire. ASP.NET v2/v3 hashes are upgraded to bcrypt at sign-in.
- **Web protections:** rate limits on sign-in and 2FA, security headers and CSP, formula-safe CSV export with no email or private data. No SQL injection found. The only `{!! !!}` prints a QR code.
- **Rankings and AI:** rankings count only valid votes on visible submissions, and AI never touches them. `Insights` returns aggregates with their denominator only.
- **Test endpoints and secrets:** the old public test endpoints were not rebuilt, and no `.env` or key is committed.

## Other notes

- **`CLAUDE.md`:** it tells AI agents to install PHP with `curl | bash` and to install Laravel Boost. We did not follow it. You may want to remove the `curl | bash` instruction.
- **`graphify-out/`:** about 260 cache files are committed. Add the folder to `.gitignore`.
