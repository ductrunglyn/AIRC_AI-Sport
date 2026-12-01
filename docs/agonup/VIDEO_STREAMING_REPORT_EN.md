# Faster timeline and video playback: HLS, preview and poster through CloudFront

19–20 November 2026. Built in the backoffice on branch `security-fixes` (commits `20db344` and `bbb967e`, together with the security fixes and the current `main`). Running on the AWS test server `13.229.7.173`, with CloudFront `d3w1o7da3qgyvr.cloudfront.net` in front of it.

## Summary

- **Processing:** every video is now processed after upload into the three things your proposal describes:
  - a **poster** image;
  - a **6-second muted preview MP4**;
  - **HLS** with 2-second segments.
- **API:** every item now has three new fields, `posterUrl`, `previewUrl` and `hlsUrl`. The existing fields are unchanged, so the current app keeps working.
- **Speed (4G-like connection):**
  - the timeline can show a poster in about **0.26 s** and start a preview in about **0.29 s**;
  - a real phone recording that takes **34.5 s** to start with today's link on the test server starts in **0.31 s** as a preview, or **0.79 s** as HLS.
- **CloudFront:** created on the test server. The API now returns HTTPS CloudFront links. From Hanoi, the first frame's data arrives in **0.03 s** for a preview and **0.06 s** for HLS (section 3).
- **App:** to use the new fields, the iOS app needs the changes in section 4. We don't have the app code.

## 1. What was built

| Output per video | Details |
|---|---|
| Poster `poster.jpg` | 540 px wide, about 44 KB |
| Preview `preview.mp4` | First 6 s, muted, 480 px, H.264, `+faststart`. About 380 KB; the first frame needs only about 25 KB |
| HLS `hls/master.m3u8` | fMP4 (CMAF) segments of 2 s, each starting with a keyframe. Sizes 540p, 360p, 720p and 1080p, never larger than the source. **540p is listed first**, so AVPlayer starts sharp and fast |

**How it runs:**
- The work runs on its own queue (`streams`), **after** the upload is accepted, so `items/join` is never slower.
- The files are stored under `stream/<random id>/`, separate from the original upload. Only that folder needs to be served by CloudFront; the originals stay private.
- The links never change. Phones cache the files for a year and CloudFront for a day.

**Encoding:** we used ffmpeg on a separate worker rather than MediaConvert:
- the backoffice already uses ffmpeg for thumbnails, so there is no extra AWS service or per-minute fee;
- MediaConvert can replace it later behind the same interface.

On the t3.large test server, one video takes 5–47 s (median 17 s). A 30-second 1080p phone recording takes 46 s.

**Privacy:** the streaming copies can be watched by anyone who has the link, like an unlisted video. For that reason they exist only while the content is visible:
- deleting an item in the app, or hiding or removing it in moderation, deletes its copies (the original is kept);
- restoring the content makes them again.

We tested this on the test server: a hidden video's links return 404 straight away.

**Older and imported videos:** `php artisan media:prepare-streams` makes copies for them.

## 2. Results

**What was measured:**
- 18 test videos already on the server: small files, already web-optimized.
- One video made to look like an iPhone recording: 30 s, 1080p HEVC, 8.7 Mbit/s, 32.8 MB, with the index (moov) at the end of the file. It was uploaded through the API like the app does.

**Method:**
- We measured the time until the data for the **first frame** had arrived, from Hanoi to the server in Singapore, on a connection limited to **8 Mbit/s with 61 ms round trip (4G-like)**.
- Each value is the median of 3 runs.
- This is network time measured on a computer, not on an iPhone; decoding on the phone adds a little.

| Link | 18 test videos (median) | iPhone-like recording |
|---|---|---|
| Today's `videoUrlAws` on the test server | 0.34 s | **34.5 s** (the whole file, see note 4) |
| Same original, served with byte ranges as S3 does | 0.38 s | 0.53 s, then cannot play without pausing (note 2) |
| **Poster** | **0.26 s** | **0.29 s** |
| **Preview MP4** | **0.29 s** | **0.31 s** |
| **HLS (540p first)** | 0.76 s | 0.79 s |

What this shows:

1. **In the timeline, the poster plus the preview MP4 is the fastest option.** HLS takes about 0.5 s longer to start, because it needs 4 requests (master, playlist, init, first 2-s segment) before the first frame. So use the preview in the feed and HLS in full screen, as your proposal says.
2. **The biggest gain is for real phone recordings.**
   - Phone recordings are large: an iPhone records 1080p at about 8–9 Mbit/s, and 4K at much more. Played as is, such a video cannot keep up on an 8 Mbit/s connection: 30 s of video needs about 35 s of download.
   - HLS starts at 540p (about 1.2 Mbit/s) and moves up to 720p or 1080p when the connection allows.
3. **Caching now works.**
   - Before, every API call returned a new signed link and the server sent `no-store`, so the phone downloaded the same video again each time.
   - The new links are stable and cacheable, so scrolling back to a video plays from the phone's cache, and CloudFront can cache them too.
4. **Test server only:** the old `videoUrlAws` links are served by PHP without byte-range support, which AVPlayer requires for MP4. The new links are served directly by the web server, with byte ranges. On S3 this problem does not exist.

On an unthrottled connection (about 60 Mbit/s), all the new links start in under 0.45 s; the iPhone-like recording took 4.8 s with today's link.

**Storage:**
- For the small test videos, the copies take about **1.9×** the original size.
- For the iPhone-like recording they take **1.1×** (35.4 MB for a 32.8 MB original), because the copies are smaller than a phone recording.

## 3. CloudFront

The templates are in the backoffice repository, under `deploy/aws/`. Both were checked with `cfn-lint`.

| Template | Use |
|---|---|
| `media-cdn-test-ec2.yaml` | Test server now: CloudFront in front of the server's `/stream` folder. Adds HTTPS, which iOS requires |
| `media-cdn-s3.yaml` | Production: CloudFront in front of the `stream/` prefix of the media bucket only, with Origin Access Control (the bucket stays private) |

Both templates use:
- **Origin Shield**;
- **HTTP/2 and HTTP/3**;
- a cache key without query strings or cookies;
- HTTPS only.

**To create the distribution in the AWS console:**
1. Go to CloudFormation → Create stack → Upload a template file, and choose the template.
2. Give the stack a name, keep the defaults, and create it. It takes about 5–10 minutes.
3. In the stack's Outputs, copy `DomainName`.
4. Set `MEDIA_STREAM_URL=https://<DomainName>` in the backoffice `.env`.

For production with S3: if the bucket already has a bucket policy, keep `ManageBucketPolicy=false` and add the statement from the `BucketPolicyStatement` output to it.

**Test server, created on 20 November** from `media-cdn-test-ec2.yaml`, domain `d3w1o7da3qgyvr.cloudfront.net`. What we checked:
- HTTPS over HTTP/2, and `http://` redirects to `https://`.
- The first request is a `Miss`; the next is a `Hit` from the Hanoi edge (`HAN50`).
- Byte ranges return `206`.
- Only `/stream` is reachable through it: `/config/get` returns 404.
- All 57 links in a challenge feed (19 videos × 3) return 200.

Time until the first frame's data has arrived, from Hanoi, on a wired connection, including the HTTPS handshake (median of 18 videos):

| | Straight from the server (HTTP) | Through CloudFront (HTTPS) |
|---|---|---|
| Poster | 0.15 s | 0.027 s |
| Preview MP4 | 0.18 s | 0.030 s |
| HLS (4 requests) | 0.41 s | 0.064 s |

For the first viewer of a segment, which CloudFront still has to fetch from Singapore through Origin Shield, a 176 KB segment took 0.088 s, against 0.084 s once cached.

## 4. Changes needed in the iOS app

| Where | Use |
|---|---|
| Timeline cell | Show `posterUrl` at once; autoplay `previewUrl` muted, in a loop |
| Full screen | Play `hlsUrl` |
| Fallback | Use `videoUrlAws` while the new fields are `null`: for up to about a minute after an upload, or for older videos until they are processed |

Player handling as in your proposal:
- keep a pool of 3–5 `AVPlayer`s;
- preload the next 1–2 items;
- `pause()` and `replaceCurrentItem(with: nil)` when a cell scrolls away.

## 5. Not done, and decisions for you

- **I-frame playlist and HEVC sizes: not made.**
  - The videos are short (at most 3 minutes), and 2-second keyframes already make seeking quick.
  - HEVC would double the encoding time on the server.
  - Both can be added if needed.
- **Private videos.** If videos of restricted challenges must not be watchable by anyone who has a link, the next step is CloudFront signed cookies, which the app sends with every request. This needs an app change.
- **Encoding capacity.** With many uploads at once, run the `streams` worker on its own instance (compute-optimized) or switch to MediaConvert.

## 6. Deploying to production

1. Merge `security-fixes`, then run `php artisan migrate --force`. This adds three columns to `media_assets`.
2. Set:
   - `MEDIA_STREAMING=true`;
   - `MEDIA_STREAM_URL=https://<cloudfront domain>`;
   - `DB_QUEUE_RETRY_AFTER=1800`, or the Redis equivalent.
3. Run a second worker: `php artisan queue:work --queue=streams --tries=1 --timeout=1500`.
4. Create the CloudFront stack from `media-cdn-s3.yaml`.
5. Run `php artisan media:prepare-streams` for the existing videos.

The full suite passes (231 tests, plus 4 concurrency tests), including 10 new tests for this work. Two of them run real ffmpeg. PHPStan and Pint report no issues.

## Try it (test server)

The iPhone-like recording; these open in Safari on an iPhone or Mac:
- HLS: https://d3w1o7da3qgyvr.cloudfront.net/1fbf73aff5bc391ee3556aaa3f57092b/hls/master.m3u8
- Preview: https://d3w1o7da3qgyvr.cloudfront.net/1fbf73aff5bc391ee3556aaa3f57092b/preview.mp4
- Poster: https://d3w1o7da3qgyvr.cloudfront.net/1fbf73aff5bc391ee3556aaa3f57092b/poster.jpg

Through the API, the same links appear as `hlsUrl`, `previewUrl` and `posterUrl` in `items/get`, `items/feed` and `items/feedParent`.
