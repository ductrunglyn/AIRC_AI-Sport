# Security fixes: review of November 2026

- **Branch:** `security-fixes`, based on `ef51230` ("Initial commit").
- **Date:** 17 November 2026.
- **Covers:**
  - the security review (findings C1–C4, T1–T13, L1–L10);
  - the end-to-end test with S3 and the AI service (findings R1–R8);
  - the dependency advisories.

## Summary

- **Fixed in code:** 29 findings, including all 4 high-severity ones.
- **Dependencies:** updated. `composer audit` and `npm audit` now report no advisories. The update also covers 11 new advisories published since the review: `laravel/framework` 13.39 → 13.42, and Symfony 8.1.7–8.1.9 → 8.1.10–8.1.11.
- **Not fixed in code:** 7 findings. They need a product decision or an infrastructure setting; the reasons are given below.
- **Tests:**
  - 46 new regression tests in `tests/Feature/Security/*FixesTest.php`, one or more per fixed finding. The finding id is in each test name.
  - Existing tests in 3 files were updated for the intended behaviour changes (`LegacyApiTest`, `Backoffice/SecurityTest`, `MediaAndAiWorkerTest`).
  - Full suite: **221 passed**; concurrency group: **4 passed**; PHPStan (level 5) and Pint: clean.
- **End-to-end check:** the branch was run with MySQL 8.4, an S3-compatible server, ffmpeg, the queue worker and the external AI worker. A simulated phone uploaded videos and joined a challenge.
  - The first `items/join` was accepted (C2).
  - Objects were stored at their plain keys (R1).
  - The upload headers were `{}` (R5).
  - All AI rows completed.
- **Read before deploying:** section 3 lists the behaviour changes.

## 1. Fixed

### High

| ID | Problem | Fix | Where |
|---|---|---|---|
| C1 | With `MEDIA_PROCESSING` off, any key was marked usable, even for a missing file | Processing is **on by default in production**. With processing off, a video is usable only once its file exists | `config/media.php`, `MediaProcessor::register()` |
| C2 | The app's first `items/join` failed with `video_not_usable`; challenges were published with a pending or failed video | `items/join`, `items/post` and `V2/publisher/createChallenge` process a still-pending video **in the request**. Challenges are created only with a usable video | `MediaProcessor::ensureProcessed()`, `ItemsController`, `V2Controller` |
| C3 | Unlimited upload size; the worker downloaded everything first | The object size is checked **before** download. Objects over `MEDIA_MAX_BYTES` (500 MB) are deleted and marked failed. The download itself is capped. `upload/url` returns `maxBytes`. (A presigned PUT cannot enforce size; see R6) | `MediaProcessor::processLocked()`, `config/media.php` |
| C4 | `legacy:import` overwrote backoffice accounts with the same id | The import **refuses to run and writes nothing** when a legacy id belongs to a user, challenge or submission it did not create. Imported users are marked (`imported_from_legacy_at`), so re-runs still work. New users and items start at id **1,000,000** (MySQL), above the legacy ids | `ImportLegacy::collisions()`, migration `2026_11_17_000001_guard_legacy_import_ids` |

### Medium

| ID | Problem | Fix | Where |
|---|---|---|---|
| T1 | `?arena=` showed another client's cycles and challenge titles | Cycles, challenges and the cycle used as the analytics period are loaded only within the current organization. The same issue on the client Challenges page was fixed too | Client pages `ai`, `analytics`, `submissions`, `report`, `challenges/index` |
| T2 | A client member could check whether an email has an account and get its username; `allowedIds` could be edited in the browser | Restricted-challenge accounts are found by **public username only**; `allowedIds` is `#[Locked]` | `client/challenges/⚡form.blade.php` |
| T4 | `/V2/discovery` had no rate limit; about 10 queries per feed entry, up to 50 entries per page | Discovery is limited to 60 per minute. Feed pages are capped at **20** entries. The viewer's favourites and blocks are read once per request, and the like/save/reaction state in one query: about 5 queries per entry | `routes/legacy-api.php`, `ItemsController::MAX_PAGE`, `Presenter::challengeEntry()` |
| T5 | ffmpeg/ffprobe accepted any container and protocol | Both run with `-protocol_whitelist file -f mov,mp4,m4a,3gp,3g2,mj2` (local MP4/QuickTime only). Checked with a real ffmpeg: an HLS playlist named `.mp4` is rejected | `FfmpegTools` |
| T6 | Model output stored as returned (prompt injection to dashboards); rows stuck in `processing` | Every result is cleaned against a **fixed schema per module**: enums, a count of 0–100, and short brand/product/activity labels with no links, emails, prices or markup. The cleaning runs when stored and again when shown, so rows from an external AI service are covered too. Rows in `processing` for 15 minutes are picked up again, and staff can retry them | `AttributeSchema`, `ProcessAnalyses`, `Insights`, `ManageAnalyses::retry()` |
| T8 | App tokens survived a password change or reset; `JWT_SECRET` fell back to `APP_KEY` | Tokens carry a password version and **stop working when the password changes**; `/user/changepass` returns a new token. In production `JWT_SECRET` must be set and differ from `APP_KEY` | `ApiToken`, `LegacyJwt`, `UserController` |
| T9 | Revoked members and staff kept reading and exporting from open tabs | `staff`, `staff.2fa` and `org` are Livewire **persistent middleware**, so they run on every `/livewire/update` request | `AppServiceProvider` |
| T13 | 2FA recovery codes shown on every visit, with no password | The Security page sits behind `password.confirm`. Codes are shown **once**, right after they are created. Generating new codes asks for the password | `⚡security.blade.php`, `routes/web.php` |

### Low

| ID | Fix | Where |
|---|---|---|
| L1 | `totalParticipants` is the real count, not capped at 50 | `Presenter` |
| L2 | An unreadable `finishDate` returns 400, not 500 | `V2Controller::createChallenge()` |
| L3 | Accept while signed out sends the visitor to sign in. The return URL is set on page load only, never to `/livewire/update` | `auth/⚡invitation.blade.php` |
| L4 | Stored file extensions come from the detected MIME type, never from the user's file name (videos, Arena logo and cover) | `client/challenges/⚡form`, `client/arenas/⚡show` |
| L5 | Feed participants exclude blocked users, in both directions | `Presenter` |
| L6 | Reports on unpublished challenges return 404, like unknown ids | `ItemsController::report()` |
| L7 | `topCreators` counts only publicly listed challenges | `V2Controller::discovery()` |
| L8 | Sponsor and external links accept only `http` and `https` | `App\Support\WebUrl`, `ManageArenas`, `PublishChallenge` |
| L9 | AI distributions no longer stop at 20,000 videos; rows are streamed with no limit | `Insights::distribution()` |
| L10 | Livewire temporary uploads accept only the video and image types the backoffice uses; `svg` removed from previews | `config/livewire.php` |

### Found in the end-to-end test

| ID | Problem | Fix | Where |
|---|---|---|---|
| R1 | On S3, objects were stored under the server path (`/app/storage/app/media/<key>`), so the old app's videos would be lost after migration | On S3 the disk root is empty (optional `MEDIA_S3_PREFIX`): objects are stored at the plain `storage_key` | `config/filesystems.php` |
| R2 | With `TRUSTED_PROXIES=*`, rotating `X-Forwarded-For` bypassed the rate limits | Sign-in, password recovery, activation and private-code checks are also limited **per account**. Backoffice sign-in has a per-email hourly limit. Registration has a daily per-IP limit. `.env.example` now says to trust only the load balancer's range | `AppServiceProvider`, `FortifyServiceProvider`, `routes/legacy-api.php`, `.env.example` |
| R3 | A failed AI row used all 3 attempts in under a second | A failed attempt waits 60 s, then 120 s. A manual retry resets the attempt count | `ProcessAnalyses::claim()`, `ManageAnalyses::retry()` |
| R4 | The scheduled `ai:process` competed with an external AI worker | `AI_WORKER=external` stops scheduling `ai:process` | `routes/console.php`, `config/services.php` |
| R5 | `upload/url` returned headers as arrays, including `Host` | Only headers the app must add, as plain strings (today `{}`) | `SocialController::uploadUrl()` |
| R7 | The queued job and `media:process-pending` could process the same video at the same time | A cache lock per video: only one process works on it, and the others wait or return | `MediaProcessor::process()` |
| Dep. | `symfony/mime` CVE-2026-45070, plus 11 newer advisories in `laravel/framework`, `symfony/http-foundation`, `http-kernel`, `routing`, `serializer`, `filesystem` | `composer update laravel/framework "symfony/*" --with-dependencies` (patch and minor versions only) | `composer.lock` |

## 2. Not fixed in code (decision or infrastructure needed)

| ID | Why not | Recommendation |
|---|---|---|
| T3 Vote inflation with new accounts | Requiring a verified email before a like counts as a vote changes the app experience; the installed apps have no verification step | Decide the rule. Registration now has a daily per-IP limit, which only raises the cost |
| T7 Private app challenges cannot be joined | A missing feature (how the creator invites people), not a code bug | Decide the product flow: invite by username, or generate an access code |
| T10 Login credentials on the query string | The installed apps send them this way | Exclude the query string of `/user/login`, `/user/recoverpass` and `/items/join` from ALB, CloudFront and nginx access logs |
| T11 Unsalted access-code hashes | Nothing creates codes yet | When codes are added: long random codes, or an HMAC with a secret |
| T12 Long-lived IAM keys | Infrastructure | Use the ECS task role. The app needs no key when the role is present |
| R6 Presigned PUT signs only the host | A presigned POST with `content-length-range` would change the upload contract for the app | The server-side size check (C3) is in place. Optionally add an S3 event that deletes oversized objects at once |
| R8 Unused uploads stay in the bucket | Needs a key layout or bucket rule | Upload to an `incoming/` prefix with a 2-day lifecycle rule and copy on registration, or run a daily cleanup of unregistered keys |

Also suggested:
- remove the `curl | bash` PHP install instruction from `CLAUDE.md` / `AGENTS.md`;
- add `graphify-out/` to `.gitignore`.

## 3. Behaviour changes to know before deploying

1. **App sign-in:**
   - Tokens issued before this version are not accepted, so app users sign in once again.
   - After a password change or reset, earlier tokens stop working. `/user/changepass` now also returns `token`.
2. **`JWT_SECRET`** must be set in production, to a value different from `APP_KEY`. Otherwise token signing fails with a clear error.
3. **`items/join` and challenge creation** may take a few seconds longer when the video has not been processed yet. They process it in the request, waiting up to `MEDIA_JOIN_WAIT_SECONDS` (20 s) if another worker holds it.
4. **Feed pages** return at most 20 entries (was 50).
5. **Restricted challenges** in the backoffice: allowed accounts are added by username, not by email.
6. **Security page:** asks for the password; recovery codes are shown once.
7. **New ids** for users and items start at 1,000,000 after the migration (MySQL). Existing rows keep their ids.
8. **S3 keys:** objects are now stored at the plain key. Copy any test objects that were uploaded with the old `/…/storage/app/media/` prefix to their plain key.
9. **New environment settings:**
   - `MEDIA_MAX_BYTES`
   - `MEDIA_JOIN_WAIT_SECONDS`
   - `MEDIA_S3_PREFIX`
   - `AI_WORKER`

   All are documented in `.env.example` and `docs/RUNBOOK.md`.

## 4. Deploying

```bash
composer install --no-dev --optimize-autoloader
php artisan migrate --force          # adds users.imported_from_legacy_at and raises the id sequences
php artisan config:cache && php artisan route:cache
php artisan queue:restart
```

Before the first deployment:
- Set `JWT_SECRET`, `TRUSTED_PROXIES` (the load balancer's range) and `LIVEWIRE_TEMPORARY_FILE_UPLOAD_DISK=s3`.
- Set `AI_WORKER=external` if the separate AI service is used.

## 5. Running the checks

```bash
php vendor/bin/pest                         # 221 tests
php vendor/bin/pest --group=concurrency     # 4 tests, real parallel processes (agonup_testing only)
php vendor/bin/pest tests/Feature/Security  # the regression tests of this review
vendor/bin/phpstan analyse && vendor/bin/pint --test
composer audit && npm audit
```
