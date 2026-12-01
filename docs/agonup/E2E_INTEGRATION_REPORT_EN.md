# AgonUp: end-to-end test of the backoffice, mobile API and AI service

**Date:** 13 November 2026 · **Backoffice commit:** `ef51230` (qrsimpleinc/agonup-backoffice, unchanged) · **Confidential:** contains security findings.

## 1. Summary

- We ran your backoffice and mobile API unmodified, with S3 storage and video processing switched on, and connected our AI service to it.
- A simulated phone uploaded real basketball videos through the API exactly as the app will. The AI results then appeared in the backoffice: in Administration → AI operations and on the client's AI Intelligence page.
- **The whole chain works.** The first upload exposed issue R1 (S3 keys). After we worked around R1 on the AI side, 17 of 17 uploads went from upload to AI results with no errors. The simulation ran 1 upload on its own, then 16 uploads, 8 at a time.
- **Measured numbers:**
  - One AI worker process handles about **165 videos per hour**.
  - The four modules cost about **$0.0035 per video** in API fees.
- **Eight new issues came up only when the system was actually run.** Three must be fixed before production:
  - **R1:** wrong S3 keys. Existing app videos would become unreachable after migration.
  - **R2:** login rate limits break behind a load balancer.
  - **R4:** the built-in AI job fails every queued video when the external AI worker is used.

## 2. What we ran

All components ran in Docker on our machine. Your code was not changed; only environment variables were set.

| Component | How it ran |
|---|---|
| Backoffice + mobile API | Laravel, `php -S`, MySQL 8.4 with your migrations and seeders (`DatabaseSeeder`, `ApiTestDataSeeder`) |
| Storage | S3-compatible test server (moto); `MEDIA_DISK=s3`, path-style endpoint |
| Video processing | `MEDIA_PROCESSING=true`, `php artisan queue:work`, ffmpeg 8.1 |
| AI | Our Python worker on `ai_analyses` (same contract as `ProcessAnalyses`), reading videos from S3 |
| Phone | Our script `agonup_e2e_upload.py`, one app user per video |

**What the script does for each video:**
1. Calls `GET /upload/url?kind=video`.
2. Uploads the file with `PUT` to the returned S3 URL.
3. Calls `POST /items/join` for the Arena challenge "Best basketball trick shot".
4. Waits until the four `ai_analyses` rows of that video are finished.

The four modules were enabled as an AgonUp administrator would do it: Clients → Demo Sports Brand → Commercial → AI modules → Enable.

## 3. Results

| Step | Result |
|---|---|
| Upload URL and S3 upload | 17/17 succeeded |
| Video processing (probe, thumbnail, `usable`) | 17/17 succeeded; about 0.1–0.2 s per video in the queue worker |
| `items/join` | 17/17 accepted. The first call always returns `video_not_usable` and the second, 2 s later, is accepted (issue C2 of the security review) |
| AI analysis | 68/68 module rows `completed` |
| Backoffice | The client's AI Intelligence page shows activity, environment, people and brand distributions; AI operations shows the counts. No errors in the server or queue logs |

**Load test: 16 videos, 8 uploads at a time, 2 AI worker processes.**
- **Videos:** the AgonUp sample videos, re-cut slightly so no earlier AI result could be reused; 3.7 MB on average.
- **Total time:** 175 s, which is 330 videos per hour with 2 workers.
- **Time from acceptance to AI results:** median 79 s, minimum 22 s, maximum 118 s. These times include waiting in the queue behind the other videos.
- **Per worker:** each AI worker process handled one video about every 22 s, mostly waiting for the AI provider. That is about 165 videos per hour, or about 4,000 a day running continuously.
- **API cost:** $0.055 for the 16 videos, about $0.0035 per video for the four modules.
- **Upload times are not representative:** everything ran on one machine, so uploads took no measurable time. Real upload speed depends on the phone's network; see the AWS plan.

## 4. Issues found by running the system

These are new; the security review (`SECURITY_REVIEW_EN.md`) covers the code-reading findings. C2 and C3 from that review were confirmed again in this run.

### R1. S3 object keys include the server's folder path (critical before migration)

- **Where:** `config/filesystems.php:54`.
- **Problem:** the `media` disk always sets `'root' => storage_path('app/media')`, also when `MEDIA_DISK=s3`. On S3, Flysystem uses `root` as a key prefix.
- **Observed:** an upload with storage key `8/video/20261113024143591_r2bhqo02.mp4` was stored in the bucket as `/app/storage/app/media/8/video/20261113024143591_r2bhqo02.mp4`.
- **Impact:**
  - The existing app's videos are at keys like `2191/video/20241020200455.mp4`, and the migration plan keeps them in place. After migration the backoffice would look for `/<install path>/storage/app/media/2191/video/…`, so every existing video and image would be missing.
  - Moving the app to another folder or container image changes the prefix and loses access to all media.
  - Any other reader of `storage_key` finds nothing: the AI worker, CloudFront paths and S3 lifecycle rules.
- **Fix:**
  ```php
  'root' => env('MEDIA_DISK', 'local') === 's3' ? env('MEDIA_S3_PREFIX', '') : storage_path('app/media'),
  ```
  Add a test that the S3 disk has an empty prefix. Objects already uploaded with the prefix must be copied to their plain key.

### R2. Rate limits behind a load balancer: either global or bypassable (high)

- **Where:** `bootstrap/app.php:30-33` and the production note `TRUSTED_PROXIES=*` in `.env.example`. This affects the throttles on `/user/login`, `/user/post`, `/user/recoverpass`, `/V2/privateAccess/validateChallenge` and the other API routes.
- **Observed with `TRUSTED_PROXIES=*`:**
  - 14 wrong logins in a row, each with a different `X-Forwarded-For`, all got `400`. None was limited to `429`.
  - With the same header, the 11th request got `429`.
  - So anyone can guess passwords and private-challenge codes without limit by changing one header.
- **Without trusted proxies behind an ALB:** every user has the ALB's IP. The limit of 10 logins per minute then applies to the whole app at once.
- **Fix:**
  - Trust only the real proxies: the VPC range of the ALB, plus CloudFront's published ranges if CloudFront sits in front of the ALB. Alternatively, take the viewer IP from CloudFront's `CloudFront-Viewer-Address` header.
  - Also limit by account (email) on login and by user on code validation.
  - Add WAF rate-based rules (see the AWS plan).

### R3. AI retries are used up in under a second (high at scale)

- **Where:** `app/Domain/Ai/ProcessAnalyses.php:21-28` and `:47-55`; `ManageAnalyses::retry()`.
- **Problem:** a failed row goes straight back to `queued`, and the same `run()` loop claims it again at once.
- **Observed:** with the provider unavailable, one `php artisan ai:process` run processed 4 rows 12 times and left all 4 `failed` with `attempt_count = 3`, in under a second.
- **Impact:** a short provider outage or rate-limit spike (429/529) fails every video queued at that moment, and each needs a manual retry. After a manual retry `attempt_count` is not reset, so the row gets only one more attempt. The runbook's "retry up to 3 times" is not what happens.
- **Fix:**
  - Add a delay before a failed row can be claimed again, for example `updated_at <= NOW() - INTERVAL 60 * POW(2, attempt_count - 1) SECOND`.
  - Reset `attempt_count` in `retry()`.
- Our AI worker already applies this delay.

### R4. The built-in `ai:process` job conflicts with an external AI worker (high, deployment)

- **Where:** `routes/console.php:19` schedules `ai:process` every minute unconditionally. `ClaudeVisionAnalyzer` throws when `ANTHROPIC_API_KEY` is empty.
- **Impact:**
  - **When our AI service is used:** if the scheduler runs (it must, for `cycles:expire`), the PHP job takes queued rows as well. Without an Anthropic key it marks them `failed` within a minute (R3). With a key, some videos get the one-thumbnail result and others ours, so the dashboards mix two models.
- **Fix:** an environment switch, for example `AI_WORKER=external`, that stops scheduling `ai:process`. The `VideoAnalyzer` binding can stay for development.

### R5. `GET /upload/url` returns headers the app must not send (medium)

- **Observed:** `"headers": {"Host": ["<bucket host>"]}`. Values are arrays, as the AWS SDK returns them, and the only header is `Host`. In our run the host was the test S3 server; on AWS it is the bucket or accelerate host.
- **Impact:** mobile HTTP clients set `Host` themselves; some refuse or mishandle it.
- **Fix:** return only the headers the app must add, as plain strings (an empty object today), and document that the body is the raw file.

### R6. Upload size and type are not enforced on S3 (medium; extends C3)

- **Problem:** Laravel's `temporaryUploadUrl()` signs only the `host` header. Even with `ContentLength` and `ContentType` options, S3 accepts any size and type.
- **Detail:** a presigned POST with `content-length-range` enforces the size, but it uses the regional endpoint.
- **Fix that also works with Transfer Acceleration:** keep the PUT. On S3's "object created" event, read the object's size and type (`HEAD`) and delete anything over the limit before any download. This is part of the AWS plan.

### R7. Each pending upload can be processed twice at the same time (low)

- **Where:** `ProcessUploadedVideo` (queued on `join`/`post`) and `media:process-pending` (every minute) both call `MediaProcessor::process()` without a lock.
- **Impact:** duplicate downloads and ffmpeg runs for the same video, which is wasted work at thousands of videos a day.
- **Fix:** claim the asset first, for example `UPDATE … SET upload_state = 'processing' WHERE id = ? AND upload_state = 'pending'`, or keep only the event-driven path.

### R8. Uploaded files that are never used stay in the bucket forever (low)

- **Problem:** an upload whose `join`/`post` never happens (the app was closed, or the user was rejected) is never registered, and nothing deletes it.
- **Fix:** upload to an `incoming/` prefix with an S3 lifecycle rule that deletes objects after 2 days, and copy the object to its final key when it is registered. Alternatively, run a daily job that deletes unregistered keys older than a day.

## 5. Changes on our side made during this test

- **S3 support in the AI worker:** `--s3-bucket` reads `storage_key` from the media bucket through the instance or task role, using a temporary file. `--s3-prefix` covers R1 until it is fixed.
- **Retry delay in the AI worker:** 60 s, then 120 s, before a failed video is tried again (R3).
- **Tests:** 2 new worker tests; all tests pass.

## 6. Reproducing

| Item | How |
|---|---|
| Upload simulation | `scripts/agonup_e2e_upload.py --api <url> --tokens <users.json> --challenge <id> --db-host … --db-name … --concurrency 8 <videos>` |
| AI worker | `scripts/agonup_worker.py --s3-bucket <bucket> --loop` (database settings in `.env`) |
| Raw results | `agonup_results/e2e_single.json` and `agonup_results/e2e_load16.json` (per-video timeline) |
