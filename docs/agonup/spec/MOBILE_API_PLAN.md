# AgonUp Mobile API — Re-implementation Plan (Laravel 13)

Source: `https://api.agonup.com/swagger/v1/swagger.json` (copied to `docs/legacy-api/swagger.json`), plus samples of live responses from public endpoints, taken 28 Oct 2026.
Companion to [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md).

---

## 0. Build status (28 Oct 2026)

**Decisions taken** (instead of waiting): a like on a participant's video is the community vote (unlike withdraws it; voting closes with the challenge or Arena cycle; no self-votes); friends, hashtags and a challenge winner are kept (new tables/column); points are computed from valid votes (no column); account activation re-sends the set-up email; private legacy challenges import as restricted; login is blocked for suspended/deleted users. Revisit any of these with the product owners.

Built in the Laravel app (`routes/legacy-api.php`; 174 tests plus 4 parallel-process tests):
- **Auth and users:** login (query-string or body, JWT), register, get, put, getNicknames, recoverpass, changepass, delete, activate, favourites, blocks, friends (request/accept/list/remove), points ranking.
- **Catalogs:** config (with `weeks`), categories, reactions, report types, hashtags (get and post).
- **Items:** get (challenge or submission), feed, feedIn (algorithm/friends/mix), feedUser, feedParent, feedSearch, getTitles, post, join, delete, like (= vote on videos), reactions, itemReactions, saved, report, winner.
- **V2:** public feed, Arena screen, discovery, private access (hashed codes), createChallenge, ranking.
- **Uploads:** `GET /upload/url` returns a presigned S3 PUT (a signed local URL in development) and the key to pass to `/items/post` or `/items/join`.
- **The core rule:** `AcceptSubmission` (one transaction, cycle row locked, quota charge, once-only notice, AI queued), proven with real parallel processes.
- **Shared id sequence** (`item_ids`), **media processing**, **AI worker**, and the **legacy import** (`legacy:import`, ids kept, dry run, ASP.NET v2/v3 password hashes accepted and upgraded).
- **Contract tests** compare responses with recordings from the live API in `tests/fixtures/legacy`; they already caught two gaps (`weeks`, `userChallenge`), now fixed.

**Not built:** social sign-in, and the public test endpoints (deliberately dropped). **Still to verify with the test accounts and the app proxy recording:** response bodies the live API does not expose without a login (login success, most error codes, item details), and the legacy relation table names in `config/legacy.php`.

## 1. What exists today

- **A live ASP.NET Core API** (Swashbuckle, RFC 7231 validation errors with `traceId`) serving the iOS/Android apps. `config/get` reports minimum app version **1.4.4**, environment `PRO` and backoffice URL `https://bo.agonup.com/`.
- **Production data since at least 2024:** item IDs around 2,600, user IDs around 4,000, 324 closed competitions, 2 Arenas.
- **57 operations in 19 groups.** Request bodies are documented (`Items`, `ItemInsert`, `ChallengeRequest`, `Users`); **response bodies are not documented at all** (every response is just `200`).
- **Auth:** `Authorization: Bearer <JWT>`; `POST /user/login?email=&pass=` (credentials in the query string). Session `tokenExpires: 360`.
- **Media:** S3 keys such as `2191/video/20241020200455.mp4`, returned both raw (`videoUrl`) and as presigned URLs (`videoUrlAws`, `imageURL`…).
- **Legacy data model:** everything is an **item**. A challenge is a parent item; a submission is an item whose `idItemChallange` points at the parent. Fields include winner (`idUserWinner`, `idItemWinner`), `weeksActive`, `limitParticipants`, `adminStatus`, `previewType` (image or video), user `points`, friends, hashtags and global categories.

## 2. Goal and constraints

Re-implement this API in the **same Laravel 13 codebase** as the backoffice, on the **new MySQL schema**, so that:

1. **The installed apps (≥ 1.4.4) keep working unchanged.** The paths, casing (`/V2/...`), query parameters, JSON keys (including the typos `idItemChallange` and `itemsRepor`), number vs string IDs (v1 uses ints, V2 uses strings), and error shapes (`{message, errorCode, success}`, 401 `{"message":"Unauthorized"}`, 400 problem-details) must all match.
2. The new rules from the specification apply behind those endpoints: Arena cycles, quota transaction, one submission per challenge, restricted/code access, local/global visibility, suspensions, and analytics events.
3. The backoffice and the API share the same Domain Actions, so there is a single implementation of each rule.

Deployment: one repository, two entry points. `api.agonup.com` serves `routes/api.php` (stateless, JWT); `bo.agonup.com` serves `routes/web.php` (sessions, Livewire). They can run on separate servers so each scales on its own.

## 3. Endpoint mapping to the new schema

Legend: ✅ maps directly · ⚠️ needs logic or adaptation · ❌ the schema has no place for it (decision needed, see §5).

### Config and catalogs
| Endpoint | New schema | Status |
|---|---|---|
| `GET /config/get` | `app_config` (keys `bo`, `challenge`, `session`, `version`) + categories | ⚠️ categories: see global categories ❌ |
| `GET /categories/get` | Only `arena_categories` exists. The global list (Sports, Games, Animals, Music, Art, Skills, Others) has no table | ❌ |
| `GET /reactions/get` | `reaction_types` (`name` = emoji → `label`, `enable` → `is_active`) | ✅ |
| `GET /itemsRepor/getReportTypes` | `report_types` (`code`, `name` → `label`, IDs 1, 2, 3, 99) | ✅ |
| `GET /hashtags/get`, `POST /hashtags/post` | No table | ❌ (currently empty `{"list":[]}`) |

### Users and auth
| Endpoint | New schema | Status |
|---|---|---|
| `POST /user/login` | `users.password_hash`; issue a JWT; record `analytics_events(sign_in)`; block suspended users | ⚠️ needs the legacy password-hash algorithm |
| `POST /user/post` (register) | `users` | ⚠️ `name`, `surname`, `birthDate`, `rol`, `points`, `loginFails`, `userStatus` are missing |
| `POST /user/put`, `GET /user/get` | `users` + `media_assets` (avatar) | ⚠️ same missing fields |
| `POST /user/activate` | `email_verified_at` | ⚠️ the flow is unclear (sends an email? takes a token?) |
| `POST /user/recoverpass`, `POST /user/changepass` | `password_reset_tokens` | ✅ |
| `DELETE /user/delete` | `account_state='deleted'`, `deleted_at` | ✅ |
| `GET /user/getNicknames` | `users.username` prefix search | ✅ |
| `GET /user/getUsersPoints` | No points column | ❌ |
| `/usersFavourites/*` | `user_favourites` | ✅ |
| `/usersBlocked/*` | `user_blocks` | ✅ |
| `/usersFriends/*` (request, accept, pending) | No table | ❌ |
| Social sign-in (Google/Apple/Facebook/TikTok/X) | `user_identities` | ⚠️ **not in Swagger.** New endpoints are needed if the apps already do social login |

### Items, challenges and submissions
| Endpoint | New schema | Status |
|---|---|---|
| `POST /items/post` (create challenge, `weeksActive`) | `challenges` + `media_assets`; `ends_at = now + weeksActive` | ⚠️ |
| `POST /V2/publisher/createChallenge` (`finishDate`) | `PublishChallenge` action (idempotent, Arena/cycle checks) | ⚠️ |
| `POST /items/join` (submit) | **`AcceptSubmission` action**: the single quota transaction (lock cycle → checks → insert submission + quota charge → increment usage) | ⚠️ critical |
| `GET /items/get` | Challenge **or** submission by ID | ⚠️ ID mapping (see §4) |
| `GET /items/feed`, `/items/feedIn`, `/V2/feed/list`, `/V2/feed/publicList` (`idLot` = paging session UUID) | Feed query over challenges + submissions with the public-eligibility scope, blocks and access rules | ⚠️ feed algorithm (types 1, 2, 3) must be specified |
| `GET /items/feedUser` (type 1 own, 2 won, 3 active) | challenges/submissions by author | ⚠️ "won" needs a winner concept |
| `GET /items/feedParent` (submissions of a challenge, `filterDate`) | `submissions` by `challenge_id` + visibility | ✅ |
| `GET /items/feedSearch`, `/items/getTitles` | `challenges.title` (consider a FULLTEXT index), reactions, likes | ⚠️ |
| `GET /items/itemReactions`, `POST /reactions/post` | `content_interactions(kind='reaction')` | ✅ |
| `POST /items/like` (toggle) | `content_interactions(kind='like')`. **Like vs vote:** the ranking needs `votes`; we must confirm whether a like on a submission *is* the vote | ⚠️ |
| `POST /items/winner` | No winner column; the spec says the ranking comes from community votes | ❌ |
| `DELETE /items/delete` | Owner delete → `global_visibility='removed'` (keeps the record and the quota charge) | ⚠️ |
| `/itemsSaved/*` | `content_interactions(kind='save')` | ✅ |
| `POST /itemsRepor/post` | `moderation_cases` (+ resolve the organization for Arena content) | ✅ |
| `GET /V2/ranking/challenge` | Valid votes on publicly eligible submissions | ✅ |
| `GET /V2/privateAccess/challenge`, `POST /V2/privateAccess/validateChallenge` | `challenge_access_codes` (hash compare), `challenge_access_grants` | ✅ |

### Arenas and discovery
| Endpoint | New schema | Status |
|---|---|---|
| `GET /V2/arena/{id}` | `arenas` + current cycle + access state (expired/suspended) | ⚠️ the `brandName` field: org name or sponsor? |
| `GET /V2/discovery` (arenas, trending, active, liveSnapshot, topCreators) | Aggregate queries; `members` = distinct participants? `topCreators.points` ❌ | ⚠️ |

### To drop or protect
`GET /test/mail/send-basic`, `GET /test/mail/send-helper` and `GET /user/test` are publicly reachable test endpoints. **Do not re-implement them publicly.** At most, expose them behind a staff token in non-production.

### Missing for the new specification
- Upload flow: a presigned S3 PUT plus a completion call (or keep the current upload mechanism, which Swagger doesn't show).
- `challenge_view` analytics event (needed for the participation rate). It can be recorded server-side on `items/get` and `feedParent`.
- Clear blocked reasons for submissions (quota reached, cycle expired, not on the allowed list, already submitted), as new `errorCode` values the apps can show.

## 3b. Rebuilding behavior without the .NET source

**Decision (28 Oct 2026): the .NET source code is not available.** We rebuild the API's behavior from the outside (black-box):

1. **Two test accounts on production** (A and B, created by AgonUp staff, not by us). They let us see relationships: favourites, blocks, friend requests, likes on each other's content, private challenges.
2. **Recorder script** (`tools/legacy-recorder`, run by the AgonUp team with their own test-account credentials in a local `.env`, never committed). It calls every endpoint with a matrix of parameters and saves request/response pairs as JSON fixtures, with presigned URL signatures and tokens removed. It covers:
   - all GET endpoints, with each `type`/`filterDate`/`order` value, paging edges (`pageSize=0`, the last page), and IDs that don't exist;
   - error cases: no token, an expired token, missing parameters, a foreign `idItem`, so we learn the `errorCode` values;
   - write endpoints **only on content the test accounts own** (create a challenge, join it with account B, like, react, save, report, then delete). Nothing touches real users' data.
3. **The JWT:** decode the payload (not the signature) of a test-account token to get the claim names and lifetime (`tokenExpires: 360` → minutes?).
4. **The apps:** use a proxy (mitmproxy/Charles) on a test phone while using the current app. This records the real call order, headers (`User-Agent`, app version), the upload mechanism (not in Swagger) and whether social sign-in endpoints exist outside Swagger. **This is the most reliable source** for what we must keep compatible.
5. **Behavior notes** written from these observations (feed ordering, what "trending" means, when `isWinner` is set, the friend request states) are reviewed with Roberto/Michele. Anything still unclear is decided by the new specification, not copied.

The fixtures become the **contract tests**: same keys, types and nullability, with values compared where they can be predicted.

Risks of a black-box rebuild:
- **Hidden server-side rules** (for example, the points calculation or the feed algorithm) can only be approximated. *Mitigation: write the approximation down, get it approved, and keep it behind one service class so it's easy to tune.*
- **Endpoints the apps call that aren't in Swagger.** *Mitigation: the proxy recording (step 4).*
- **App-version differences.** *Mitigation: record from the oldest supported version (1.4.4) and the latest one.*

## 4. Data migration from the legacy database

| Legacy | New |
|---|---|
| Users | `users` (keep the **same IDs** so JWTs, S3 key prefixes `{idUser}/…` and app caches stay valid), `media_assets` for avatars |
| Parent items (`idItemChallange` null or self) | `challenges` (keep the same ID) + `media_assets` for the parent video/image |
| Child items | `submissions` (keep the same ID). **The challenge and submission ID spaces must not overlap**, because the apps use one `idItem` namespace. Use the legacy ID in both tables and set the AUTO_INCREMENT values above the legacy maximum |
| Likes, reactions, saves | `content_interactions` |
| Arenas (2) | `organizations` + `arenas` + one `arena_cycles` row each |
| Reports | `moderation_cases` |
| Favourites, blocks | `user_favourites`, `user_blocks` |
| Friends, hashtags, points, winners, global categories | Depends on the decisions in §5 |

Because `items/get?idItem=` can return either type, the API needs a resolver: look for the ID in `challenges` first, then in `submissions`. This works only because both tables share one ID space. Keep it that way with an `item_ids` sequence table, or by giving new rows IDs from one shared counter.

ETL: Artisan commands (`legacy:import users|items|interactions…`), idempotent and re-runnable. They read the legacy DB through a second connection. Rehearse the full import on staging, then run a final delta import at cutover.

Media: the S3 objects stay where they are. Only `media_assets.storage_key` rows are created, with `upload_state='usable'`.

Passwords: if we get a database dump, the hash format can usually be recognized from the hashes themselves (for example, ASP.NET Identity v3 hashes are base64 strings starting with `AQAAAA`). Then we verify legacy hashes on login and rehash to bcrypt/argon2 in `password_hash`.

### 4.1 Database access is needed even without the source

The data migration needs **at least a one-time database dump** (or read access to a replica). This is a separate question from the source code: the database probably lives in AgonUp's own AWS account (RDS or SQL Server), so whoever runs the AWS account can export it.

**If there is no database access at all (last resort):**
- Users, challenges, submissions, likes counts and Arenas can be pulled through the public API (`items/feed`, `feedUser`, `feedParent`, `user/get`, `V2/discovery`) with a staff token. Records the API never returns (deleted items, private challenges, reports, blocks between other users, likes per user) **would be lost**.
- Passwords cannot be migrated: every user resets their password on first login (`recoverpass` email; this needs an email for every user).
- S3 objects are unaffected, as long as we get access to the bucket.

This is a serious loss of data and a worse user experience. **The plan assumes a database dump is obtained.** Treat it as a blocking item for phase A5.

## 5. Decisions needed (blocking)

1. ~~.NET source code~~: **not available** (see §3b). Still needed: **two production test accounts**, **a test phone with the current app for proxy recording**, **a database dump** (§4.1) and **access to the S3 bucket and the AWS account**.
2. **Friends, hashtags, points, winners, global categories, `limitParticipants`, image challenges (`previewType`), user name/surname/birthDate:** keep them (add tables or columns to the schema), or retire them in a new app version?
3. **Like = vote?** The schema keeps them separate. If a like on a submission is the community vote, `POST /items/like` must write `votes` (and remain a toggle).
4. **App release plan:** big-bang compatible replacement (recommended), or a new app version on cleaner `/v3` endpoints with the legacy endpoints kept for older versions until `minimalVersion` is raised.
5. **JWT format:** do the apps read any claims (user ID, expiry)? This is answered by decoding a test-account token (§3b step 3). Sessions issued by the old API won't be valid on the new one (we don't know its signing key), so **every user is logged out once at cutover**. The apps need to handle a 401 by showing the login screen; confirm they do.
6. **Feed algorithm** for `feedIn` types 1, 2, 3, "trending" and `idLot` paging.

## 6. Implementation approach

- `routes/api.php` with `Route::domain('api.agonup.com')`; controllers under `App\Http\Controllers\Api\Legacy\*`, one per Swagger tag.
- **Legacy resources:** one `JsonResource` per legacy payload (`LegacyItemResource`, `LegacyFeedEntryResource`, `DiscoveryResource`…) that converts the new models into the old JSON. This keeps the old format out of the domain code.
- **Contract (golden) tests:** record real responses from the current API for a fixed test account, normalize the volatile fields (presigned URLs, dates), and assert that the Laravel responses have the same keys, types and nullability. The Swagger JSON becomes a request-validation test via `league/openapi-psr7-validator`.
- JWT via `firebase/php-jwt` (or `php-open-source-saver/jwt-auth`) with a custom guard. Rate limits on login, recoverpass and join.
- Accept `email`/`pass` in the query string for compatibility, but also accept a JSON body, and **strip them from access logs**.
- Presigned URLs through `Storage::temporaryUrl()`, which works on S3 and, in development, on the local disk.
- Load test the feed and join endpoints before cutover (k6).

## 7. Phases and estimate (in addition to the backoffice plan)

| Phase | Content | Estimate |
|---|---|---|
| A0 | Black-box discovery (§3b): recorder script, proxy recording of the apps, behavior notes, JWT claims; get the DB dump; close the §5 decisions; update the schema | 2–2.5 weeks |
| A1 | Auth (login, register, JWT, recover/change pass, activate, delete), catalogs, config | 1.5 weeks |
| A2 | Challenges (post/createChallenge), join with the quota transaction, items/get, private access, ranking | 2 weeks |
| A3 | Feeds (feed, feedIn, feedUser, feedParent, feedSearch, publicList, discovery, Arena) | 2 weeks |
| A4 | Social: likes, reactions, saves, favourites, blocks, reports (+ friends/hashtags/points if kept) | 1–1.5 weeks |
| A5 | Legacy data ETL + rehearsal on staging | 1.5 weeks |
| A6 | Contract test pass, load test, parallel run, DNS cutover, rollback plan | 1 week |

**About 11–12 weeks for one developer** (A0 is one week longer because there is no source code). The API work fits after backoffice Phase 0, because it reuses the models and Domain Actions. With two developers (one on the backoffice, one on the API), the overall timeline is about **14–15 weeks**.

Cutover: announce a short maintenance window (all users are logged out once, see §5.5) → freeze writes on the old API → final delta ETL → point `api.agonup.com` at Laravel → smoke-test with the apps → keep the old stack ready for a quick rollback for 1–2 weeks.
