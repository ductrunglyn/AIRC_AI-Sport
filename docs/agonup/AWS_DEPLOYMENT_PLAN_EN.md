# AgonUp on AWS: deployment plan and cloud infrastructure analysis

**Date:** 13 November 2026 · **Version:** draft for joint review

**Scope:**
- The Laravel backoffice and mobile API, at commit `ef51230`.
- Video upload, processing and delivery.
- The AI analysis service.

**Goals:**
- Thousands of videos a day.
- Fast uploads from phones (S3 Transfer Acceleration).
- Fast playback (CloudFront).

**Basis:**
- Your code, `docs/RUNBOOK.md` and `docs/DEVELOPMENT_PLAN.md`.
- Our end-to-end test of 13 November (`E2E_INTEGRATION_REPORT_EN.md`).
- Every throughput and AI cost figure below is either measured in that test or derived from it. Everything else is an assumption, marked as such.

## 1. Sizing assumptions (please confirm)

| Item | Assumption | Why it matters |
|---|---|---|
| Videos per day | **5,000** design point; the plan scales to 20,000 by raising task counts | Worker counts, AI cost |
| Busiest hour | 15 % of the day, about **750 videos per hour** | Autoscaling limits |
| Video length | ≤ 180 s (`MEDIA_MAX_SECONDS`) | Processing time, upload size |
| Average upload | **15 MB**, if the app compresses to 720p or 1080p. Phone originals can be 100 MB to over 1 GB for 180 s | Upload time, storage |
| Views per video | 20 views × 10 MB watched, as an example | CloudFront cost, which is the largest variable cost |
| Region | The region of your existing RDS database and S3 bucket. The runbook says RDS is fixed, so everything else goes next to it | Latency, data-transfer cost |

## 2. Architecture

```mermaid
flowchart LR
  subgraph Phones
    APP[Mobile app]
  end
  subgraph Edge
    CF[CloudFront<br/>+ AWS WAF]
    S3A[S3 Transfer<br/>Acceleration endpoint]
  end
  subgraph VPC["VPC (private subnets, 2 AZs)"]
    ALB[Application Load Balancer]
    WEB[ECS Fargate: web<br/>backoffice + API]
    Q[ECS Fargate: queue workers]
    MED[ECS Fargate: media workers<br/>ffprobe / ffmpeg]
    AI[ECS Fargate: AI workers<br/>Python]
    SCH[ECS Fargate: scheduler<br/>1 task]
    RDS[(RDS MySQL 8.4<br/>Multi-AZ)]
    REDIS[(ElastiCache Valkey/Redis<br/>cache, sessions, locks)]
    SQS[[SQS queues<br/>default · media · ai]]
  end
  S3[(S3 media bucket<br/>private, versioned)]
  LLM[AI provider API]

  APP -- "1. GET /upload/url" --> CF --> ALB --> WEB
  APP -- "2. PUT video (accelerated)" --> S3A --> S3
  S3 -- "3. ObjectCreated event" --> SQS
  SQS --> MED -- "probe, thumbnail, usable" --> RDS
  APP -- "4. POST /items/join" --> CF
  WEB -- "queue ai_analyses rows" --> RDS
  AI -- "claim rows, read video" --> RDS
  AI --> S3
  AI --> LLM
  APP -- "5. play video / thumbnail" --> CF -- "OAC" --> S3
  WEB --- REDIS
  WEB --- SQS
  Q --- SQS
  SCH --> RDS
```

### Request paths

| Path | Route | Notes |
|---|---|---|
| API and backoffice | Route 53 → CloudFront → ALB → ECS web | CloudFront terminates TLS near the user and keeps connections to the ALB open. API responses are not cached; `/build/*` assets are cached for a year |
| Upload | Phone → S3 Transfer Acceleration → S3 | The video never passes through PHP. Acceleration routes the upload into the nearest AWS edge location and over the AWS network |
| Processing | S3 event → SQS → media worker | Starts the moment the upload ends, instead of when the app calls `join` |
| AI | Our worker claims `ai_analyses` rows, reads the video from S3 through the task role, writes results | Same table contract as today. No change to the backoffice except R4 |
| Playback | Phone → CloudFront → S3 (Origin Access Control) | Replaces S3 presigned URLs. Cached at the edge, so repeat views do not reach S3 |

## 3. Storage and upload: S3 with Transfer Acceleration

1. **Bucket:**
   - One private bucket, for example `agonup-media`. Do not put dots in the name: Transfer Acceleration needs a DNS-compatible name.
   - Block Public Access on.
   - Default encryption (SSE-S3).
   - Versioning on, as the runbook says, plus a lifecycle rule that expires old versions after 30 days.
2. **Transfer Acceleration (the fast-upload flag):**
   - Enable it on the bucket.
   - Add one setting to the `media` disk in `config/filesystems.php`:
     ```php
     'use_accelerate_endpoint' => (bool) env('AWS_USE_ACCELERATE_ENDPOINT', false),
     ```
     We checked that with this setting `temporaryUploadUrl()` signs URLs for `agonup-media.s3-accelerate.amazonaws.com` instead of the regional host.
   - It must not be combined with `AWS_ENDPOINT` or path-style URLs.
   - AWS charges the acceleration fee only when the accelerated upload is faster. Use the AWS speed-comparison tool from your main markets before deciding.
3. **Fix R1 before anything is uploaded:**
   - The S3 disk must not use `storage_path()` as its root.
   - Existing app media at `{userId}/video/…` keys must stay readable.
4. **Large originals:**
   - If the app uploads unprocessed phone video (hundreds of MB), add presigned multipart upload: `CreateMultipartUpload`, presigned `UploadPart` URLs, then `CompleteMultipartUpload`. Parts are uploaded in parallel and retried individually, which matters on mobile networks.
   - Better still, compress on the phone to 720p or 1080p at about 5–8 Mbit/s before uploading. That makes uploads 5–20 times smaller.
5. **Limits enforced after upload (R6, C3):**
   - The S3 event is sent to SQS.
   - The media worker first checks the object's size and type with `HEAD`.
   - Anything over the limit, or not `video/*`, is deleted and the asset is marked `failed` before any download.
6. **Lifecycle:**
   - Uploads land under `incoming/` and are deleted after 2 days unless registered (R8).
   - Registered media moves to S3 Intelligent-Tiering after 30 days.

## 4. Processing: event-driven media workers

- **Trigger:** S3 `ObjectCreated` → SQS queue `media`, with a dead-letter queue after 5 receives. An ECS service of media workers reads the queue. It can be Laravel `queue:work sqs` with a job that wraps `MediaProcessor::process()`, or a small dedicated worker.
- **Changes in the backoffice:**
  - `register()` should find an asset that is already processed, or create a `pending` one that the event will complete.
  - `ProcessUploadedVideo` and `media:process-pending` remain as a safety net, with a lock (R7).
  - With most videos processed before the app calls `join`, issue C2 (first `join` rejected) mostly disappears. The proper fix in the security review still applies.
- **Speed:** in our test, probing a short video and making its thumbnail took 0.1–0.2 s after download.
  - For 180 s videos, budget about 2–5 s each, mostly for reading the file from S3.
  - One 1 vCPU worker handles more than 700 videos per hour. Two tasks cover the design point with room for failure.
- **Playback quality (optional, phase 2):**
  - Today the original file is played.
  - For the smoothest playback on every phone, create a 720p H.264 rendition with `+faststart` (or HLS) using AWS Elemental MediaConvert.
  - This roughly halves delivery bytes for typical phone originals and starts playback faster. MediaConvert is billed per output minute, so confirm it is needed before turning it on.

## 5. AI analysis

- **Service:** our Python worker, as its own ECS service. It reads `ai_analyses` with `FOR UPDATE SKIP LOCKED`, which is the same contract as `ProcessAnalyses`, so any number of tasks can run.
- **Disable `ai:process` in the scheduler when it runs (R4).**
- **Measured throughput:** one worker process handles one video about every 22 s, about 165 videos per hour. Most of that time is spent waiting for the AI provider, so the tasks are small (0.5 vCPU, 1 GB).

| Load | Workers needed |
|---|---|
| 5,000 per day on average (208 per hour) | 2 |
| Busiest hour (750 per hour) | 5 |
| 20,000 per day, busiest hour (3,000 per hour) | about 20 |

- **Autoscaling:** publish the number of `queued` rows as a CloudWatch metric each minute, and scale the AI service between 2 and 10 tasks to keep it under about 300 (about 15 minutes of work).
- **Provider limits:** about 2.3 requests per video. 750 videos per hour is about 30 requests per minute, far below typical account limits. Failed rows wait 60 s, then 120 s, before another try, so a provider outage does not fail the queue.
- **Cost:** measured **$0.0035 per video** for the four modules. That is about **$17.50 per day, or $525 per month, at 5,000 videos a day.** Results are cached by file hash, so re-processing the same file is free.
- **Secrets:** the AI provider key lives in Secrets Manager. The S3 read and database access use the task role and RDS credentials from Secrets Manager. There are no static AWS keys.

## 6. Application tier

| Service | Size (start) | Scaling | Notes |
|---|---|---|---|
| web (nginx + php-fpm, or Laravel Octane) | 1 vCPU / 2 GB × 2 | 2–8 tasks on CPU > 60 % and ALB requests per target | Run `php artisan config:cache route:cache view:cache` in the image. OPcache on |
| queue workers (`default`) | 0.5 vCPU / 1 GB × 2 | 1–4 tasks on SQS depth | Exports, mail, notifications |
| media workers | 1 vCPU / 2 GB × 2 | 2–6 tasks on SQS `media` depth | ffmpeg in the image. Temporary disk 20 GB or more |
| AI workers | 0.5 vCPU / 1 GB × 2 | 2–10 tasks on queued AI rows | Section 5 |
| scheduler | 0.25 vCPU / 0.5 GB × 1 | fixed at 1 | `schedule:run` every minute (`cycles:expire`, `ai:enqueue-missing`). Never run 2 |

- **Hosting choice:**
  - `DEVELOPMENT_PLAN.md` §14 leaves hosting open (Laravel Cloud, Forge on EC2 or ECS).
  - For thousands of videos a day we recommend **ECS Fargate**: each worker type scales on its own queue, there are no servers to patch, and IAM roles are attached per service.
  - Forge on an EC2 Auto Scaling group also works and is simpler at first. The queue split and the S3/SQS design stay the same.
- **Laravel settings:**
  - `QUEUE_CONNECTION=sqs`, with `default` and `media` queues.
  - `CACHE_STORE=redis` and `SESSION_DRIVER=redis` on ElastiCache. The rate limiter needs a shared cache across tasks.
  - `MAIL_MAILER=ses`, `LIVEWIRE_TEMPORARY_FILE_UPLOAD_DISK=s3`, `APP_DEBUG=false`.
- **Trusted proxies (R2):**
  - Do **not** use `TRUSTED_PROXIES=*`. Trust only the VPC range (ALB) and the CloudFront origin-facing ranges.
  - Also add an account-based login limit. Without this, rate limits are either global or bypassable.

## 7. Database and cache

- **RDS for MySQL 8.4, Multi-AZ:**
  - Start with `db.m7g.large` (2 vCPU, 8 GB).
  - gp3 storage, 100 GB, auto-scaling.
  - Automated backups and point-in-time recovery, 14 days.
  - Performance Insights on.
  - Parameter `time_zone = +00:00`.
  - The write load at 5,000 videos a day is small (about 10 rows per video). Analytics pages are the heavier readers; add a read replica if they slow down.
- **ElastiCache (Valkey or Redis):** `cache.t4g.small` with a replica, for cache, sessions, rate limits and locks.
- **Connections:** each web task opens one connection per php-fpm child. Keep `pm.max_children` × tasks under the instance's limit, or use RDS Proxy when scaling past 8 web tasks.

## 8. Delivery: CloudFront

- **One distribution with behaviours:**
  - `/build/*`: S3 or the app origin, cached for a year.
  - `/media/*`: the S3 origin with Origin Access Control. The bucket allows reads only from this distribution.
  - Default: the ALB, not cached, all headers forwarded.
  - A separate distribution or alternate domain for `api.agonup.com` if `API_DOMAIN` is used.
- **Private media:**
  - Today the API returns S3 presigned URLs (`videoUrlAws`), which bypass any cache.
  - Switch to CloudFront signed URLs or signed cookies: a trusted key group, 1–6 hours of validity. Keep the signature out of the cache key, so one cached copy serves all viewers.
  - This also removes S3 data-transfer-out charges: S3 to CloudFront is free, and CloudFront's per-GB price is lower than S3's.
- **Video settings:** `Range` requests work through CloudFront for MP4. Enable HTTP/3 and compression for API JSON.
- **AWS WAF on CloudFront:**
  - Managed common rules and known-bad-inputs rules.
  - Rate-based rules on `/user/login`, `/user/recoverpass` and `/V2/privateAccess/validateChallenge`, per IP: 20 requests per 5 minutes.
  - A general rate limit on the API.

## 9. Security and operations

- **Network:**
  - Private subnets for ECS, RDS and ElastiCache.
  - An **S3 gateway endpoint**, which is free, so workers read videos without NAT charges.
  - A NAT gateway only for outbound calls to the AI provider and mail.
- **Access:**
  - IAM task roles, one per service, with least privilege: the web service can sign uploads and read media; media workers can read, write and delete under `incoming/` and media keys; AI workers can only read.
  - Secrets Manager for the database, `APP_KEY`, `JWT_SECRET` and the AI key.
- **Monitoring with CloudWatch alarms on:**
  - ALB 5xx rate and p95 latency.
  - SQS age of oldest message (`media` over 5 minutes).
  - Queued AI rows (over 30 minutes of work).
  - Failed AI rows.
  - RDS CPU, connections and free storage.
  - ECS task restarts.
  - Logs go to CloudWatch Logs with 30-day retention.
- **Deployments:** CI builds one image (`composer install --no-dev`, `npm run build`). ECS rolling deploys run `php artisan migrate --force` as a one-off task. Blue/green comes later.
- **Before go-live, from our reviews:**
  - Fix C4 before any legacy import.
  - Fix C1–C3 and R1, R2, R4 before media goes live.
  - Fix R3 and R5–R8 in the first iteration.

## 10. Indicative monthly cost (5,000 videos a day)

- **Prices:** AWS on-demand list prices in us-east-1, rounded. EU regions are typically 5–15 % higher.
- **Savings:** Fargate and RDS reserved capacity lowers the fixed costs by 20–40 %.
- **Please check these figures in the AWS Pricing Calculator for your region.**

| Item | Basis | ≈ USD / month |
|---|---|---|
| ECS Fargate, all services | about 10 tasks on average, more in the busiest hours (Section 6) | 250–350 |
| RDS MySQL 8.4 Multi-AZ, `db.m7g.large` + 100 GB gp3 | | 270–300 |
| ElastiCache `cache.t4g.small` × 2 | | 45–50 |
| ALB + NAT gateway + WAF | | 100–150 |
| CloudWatch logs and metrics | | 30–60 |
| **Fixed infrastructure** | | **≈ 700–900** |
| S3 storage | 75 GB per day of new video, about 2.3 TB per month added. Grows by about $50 each month in Standard; Intelligent-Tiering lowers older data | 50 in month 1, about 600 after 12 months |
| Transfer Acceleration | 2.3 TB per month × $0.04/GB, charged only when faster | up to about 90 |
| CloudFront delivery | example: 5,000 × 20 views × 10 MB = 30 TB per month | about 2,500 |
| AI analysis, 4 modules | measured $0.0035 per video | about 525 |

**Delivery dominates.** It depends on the number of views and on how many bytes each view downloads. Compressing on the phone, or a 720p rendition, is the main way to reduce it.

## 11. Rollout

1. **Infrastructure as code:**
   - Write Terraform or CDK for the VPC, RDS, ElastiCache, S3 (acceleration, lifecycle, events), SQS, ECS services, ALB, CloudFront and WAF.
   - Create a staging environment with the same shape and smaller sizes.
2. **Backoffice fixes:** R1, R2, R4 and the `use_accelerate_endpoint` setting. Then wire the S3 event to the media queue (Section 4).
3. **Load test in staging:**
   - Replay our upload simulation (`agonup_e2e_upload.py`) at 2–3 times the expected busiest hour from a phone-like network.
   - Check that queues stay short and the alarms stay quiet.
4. **Production cutover:**
   - Import legacy data after the C4 fix.
   - Point the existing bucket's keys to `media_assets` without a prefix.
   - Switch DNS.
   - Watch the alarms for the first week.

## 12. Questions for AgonUp

1. Which AWS region are the current RDS database and S3 bucket in, and where are most users?
2. Expected videos per day at launch and in a year, and expected views per video?
3. Does the app compress video before upload? What are the typical size and resolution?
4. Who will host and operate the stack (your team, us, or a managed option like Laravel Cloud)?
5. Should playback stay as the original file, or should we add a 720p/HLS rendition?
