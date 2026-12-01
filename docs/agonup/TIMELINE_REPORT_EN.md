# Timeline: old queries applied to the API, and Redis (ElastiCache) evaluation

25–28 November 2026. The changes are in commits `9a58400` and `6fc3192` on branch `security-fixes`. They are running on the test server, https://apipre.agonup.com.

## 1. What the old app did, and what the API does now

We compared your queries (`FeedQuery`, `FeedPublicQuery`, `DiscoveryQuery`, `RankingQuery`, `ArenaQuery`) with the screens in `agonup-screens.pdf`. In the old app, the Feed / Reels screen calls `V2/feed/list`, or `V2/feed/publicList` before sign-in.

| | Old app | API before | API now |
|---|---|---|---|
| What the timeline lists | Challenges **and the videos posted to them** | Challenges only | Challenges and posted videos |
| Order (signed in) | Score, then finish date | Newest first | **Score**, then finish date |
| Order (before sign-in) | Finish date, then score | Newest first | Finish date, then score |
| Score | reactions + 3 × likes − 50 × (times this user opened it) + 200 while open + 100 if sponsored | — | **The same** |
| Videos already seen | Every item on a `V2/feed/list` page is written to `ItemsViewed` in the background, and moves down next time | Not recorded | **The same**: every item on a signed-in timeline page counts one view (new table `item_views`), written after the response is sent. `items/get` and the public list count nothing |
| Blocked users | Content of users I blocked is hidden, including videos posted to their challenges | Hidden both ways, challenges only | Hidden **both ways** (users I blocked and users who blocked me), including videos posted to their challenges |
| Deleted accounts | Hidden | Shown | Hidden |
| Discovery "trending" | Public challenges by score | By number of participants | Public challenges by score |

**Endpoints:** `items/feed` returns the same timeline as `V2/feed/list`.

**Entry format:** a posted video in the timeline has the old entry shape, checked against the response recorded from the live API:
- `itemsRelateds` starts with the video itself, then the challenge;
- `userChallenge` is the video's author and `userParent` the challenge creator;
- the item also has `nicknameParent` and `urlPhotoParent`.

**Ranking and arena:** `V2/ranking/challenge` and `V2/arena/{id}` were not changed in this step.

**Tests:** 9 new tests cover the score weights, the view penalty, the order before sign-in, blocks in both directions, the entry shape, paging and Discovery. The full suite passes (240 tests, plus 4 concurrency tests); PHPStan and Pint report no issues.

## 2. Your answers, applied

1. **No boost for followed creators.** The timeline keeps the old ranking; it only hides blocked users.
2. **Views are counted as the old `V2/feed/list` did.** Every item on a page the user was given counts one view. The view is written after the response is sent, so the app never waits for it.

We checked this on the test server:
- a user who loads a page of 5 gets 5 views;
- on the next call those 5 items move down and 5 others appear;
- the public list and `items/get` add no views.

## 3. Should the timeline use Redis (ElastiCache)?

The score above is computed in MySQL on each request, for every visible item. We measured the query that orders one page of 20 on MySQL 8.4 with synthetic data. The database had 256 MB of buffer pool (a small server); each value is the median of 5 runs.

| Items (challenges + videos) | Likes and reactions | One page, signed in | Before sign-in | Discovery trending |
|---|---|---|---|---|
| 5,500 (about 2× today) | 81,000 | **41 ms** | 38 ms | 5 ms |
| 55,000 | 823,000 | **420 ms** | 403 ms | 50 ms |
| 420,000 | 3,150,000 | **3,340 ms** | 2,890 ms | 174 ms |

**What this shows:**
- The time grows in line with the number of items, because every request scores every item.
- **Today (about 2,600 items) Redis is not needed:** ordering a page takes well under 50 ms.
- **From about 20,000–50,000 items the query becomes slow** (hundreds of milliseconds and more), and Redis, or a precomputed score, is the right fix.

**Recommended design** when that point is near:

1. **Keep the part of the score that is the same for everyone in a Redis sorted set**, for example `timeline:global`. That part is reactions + 3 × likes + 200 while open + 100 if sponsored. Keep it up to date:
   - add 3 points on a like (`ZINCRBY`) and 1 on a reaction;
   - add new challenges and videos, and remove hidden or deleted ones;
   - run a scheduled job that subtracts 200 when a challenge closes.

   A second sorted set ordered by finish date then score serves the timeline before sign-in.
2. **Apply the per-user parts at read time:**
   - read the top few hundred items from the sorted set;
   - subtract 50 × that user's views (one indexed lookup, or a Redis hash per user);
   - drop blocked users (a Redis set per user);
   - re-sort and return the page.
3. **Store less in MySQL:** MySQL keeps the likes, reactions and views. Redis only holds the ranking, so it can be rebuilt from MySQL at any time.

**Size and cost:**
- 420,000 items take about 40 MB in a sorted set, so the smallest node, `cache.t4g.micro`, is enough.
- That node costs roughly 12–18 USD per month; double it for a replica in a second zone. Please check the AWS Pricing Calculator for your region.
- The same Redis can also carry the queue, the cache, the locks used by media processing, and the rate limits. Your production notes already plan `QUEUE_CONNECTION=redis` and `CACHE_STORE=redis`.

**A cheaper first step without new infrastructure:**
- store the shared score in a MySQL column, kept up to date the same way;
- index that column, so a page becomes a short index read.

This removes most of the cost measured above; Redis can come later. Both fit behind the new `Timeline` class without changing the API.

**Our recommendation:**
- No Redis for the launch.
- Add the precomputed score (MySQL or Redis) before the content passes about 20,000 items, or when the feed's response time passes about 300 ms.
- Use ElastiCache for the queue and cache in production anyway.

We can build either step when you decide.
