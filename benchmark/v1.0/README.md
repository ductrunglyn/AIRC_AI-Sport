# Sport/Brand benchmark v1.0

Built 2026-12-23 by `scripts/build_benchmark.py`. Every number below is also in `results.json`; the frozen set (videos and
labels by SHA-256, source, split) is in `dataset.json`, a copy of the labels in `labels/`. Check it with `python scripts/build_benchmark.py --version 1.0 --check`.

- **33 videos** in the set. **28** have labels verified by a person (140 attempts):
  accuracy is measured on these. The rest wait for a person to label them:
- `first_try_guys_basketball_challenge_-_720p`
- `night_shift_basketball_challenge_late_night_hoops_shorts_basketball_-_720p`
- `taking_on_the_hardest_basketball_challenge_ever_created_basketball_recovery_-_720p`
- `the_last_one_broke_the_hoop_rating_strangers_shots_shorts_-_720p`
- `the_pass_or_the_shot_-_720p`
- **Split v2** (`config/split_v2.yaml`): 11 tuning and 22 test videos; no account, venue or series is in both.
- A predicted attempt is right when its release is within 1 s of a labelled one. Small sample: differences of a few points between
  configurations are not significant.

## Shots, all labelled videos (28 videos, 140 attempts)

| Configuration | P / R / F1 | Made/missed | Shooter | Release error |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.942 / 0.929 / **0.935** | 89 % | 90 % | 0.06 s |
| gpt-6-luna, detection only | 0.897 / 0.936 / **0.916** | 59 % | 73 % | 0.15 s |
| gemini-3.5-flash-lite, 3 stages | 0.902 / 0.793 / **0.844** | 65 % | 88 % | 0.12 s |
| gemini-3.1-flash-lite, 3 stages | 0.674 / 0.900 / **0.771** | 62 % | 83 % | 0.14 s |
| gpt-6-luna, real-time path on AWS (deployed) | 0.971 / 0.964 / **0.968** | 92 % | 90 % | 0.05 s |

## Shots, test videos only (18 videos, 73 attempts; never used for tuning)

| Configuration | P / R / F1 | Made/missed | Shooter | Release error |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.942 / 0.890 / **0.915** | 89 % | 83 % | 0.07 s |
| gpt-6-luna, detection only | 0.904 / 0.904 / **0.904** | 55 % | 86 % | 0.18 s |
| gemini-3.5-flash-lite, 3 stages | 0.849 / 0.767 / **0.806** | 64 % | 79 % | 0.13 s |
| gemini-3.1-flash-lite, 3 stages | 0.681 / 0.877 / **0.766** | 62 % | 77 % | 0.16 s |
| gpt-6-luna, real-time path on AWS (deployed) | 0.972 / 0.945 / **0.958** | 91 % | 91 % | 0.06 s |

## Tokens, cost, time, errors

| Configuration | Videos run | Tokens in / out | Cost per video | Time per video, median / p95 | Failed runs, repeated until done |
|---|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 33 | 3,205,618 / 384,179 | $0.0154 | 58 / 282 s | 0 |
| gpt-6-luna, detection only | 33 | 1,227,505 / 188,368 | $0.0066 | 40 / 199 s | 0 |
| gemini-3.5-flash-lite, 3 stages | 33 | 7,450,059 / 97,200 | $0.0744 | 18 / 56 s (15 videos) | 13 |
| gemini-3.1-flash-lite, 3 stages | 33 | 9,907,894 / 140,499 | $0.0812 | not measured | 22 |
| gpt-6-luna, real-time path on AWS (deployed) | 33 | – | $0.0166 | 37 / 80 s | 0 |

Time is the model time of one video processed on its own (segments one after another), except the real-time row: wall time on the
partner's server. The Gemini key is on the free tier, whose limits make requests wait: only times of runs without such waits are given
(with their number of videos), and nearly all its failed runs are refusals for exceeding the limit (the others: three timeouts and one unavailable service). Every video got a result from every
configuration. Prices: `config/pricing.yaml`; the free tier was not billed, the cost is what the same tokens cost at the paid price.

## Brands (13 original videos)

| Model | Found / reference | Known wrong | Not checked | Tokens in / out | Cost, 13 videos |
|---|---|---|---|---|---|
| gpt-6-luna | 63/63 (100 %) | 5 | 5 | 514,817 / 88,586 | $0.096 |
| gemini-3.5-flash-lite | 42/63 (67 %) | 0 | 11 | 792,832 / 30,588 | $0.314 |
| gemini-3.1-flash-lite | 39/63 (62 %) | 0 | 14 | 792,832 / 34,642 | $0.250 |

The reference lists the brands that Claude confirmed from the pictures in October, among those gpt-6-luna reported. No person has checked it
(corrected on 2026-12-27: this page used to say that a person had). It also favours gpt-6-luna: read the other rows as agreement with that
list. "Not checked" brands are neither right nor wrong.
