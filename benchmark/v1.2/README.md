# Sport/Brand benchmark v1.2

Built 2026-12-28 by `scripts/build_benchmark.py`. Every number below is also in `results.json`; the frozen set (videos and
labels by SHA-256, source, split) is in `dataset.json`, a copy of the labels in `labels/`. Check it with `python scripts/build_benchmark.py --version 1.2 --check`.

- **33 videos** in the set. All have labels verified by a person (161 attempts). The labels of 5 of them were first filled in
  from the frames by Claude, which is not one of the compared models, then checked and signed by the person named in `verified_by`.
- **Split v2** (`config/split_v2.yaml`): 11 tuning and 22 test videos; no account, venue or series is in both.
- A predicted attempt is right when its release is within 1 s of a labelled one. Small sample: differences of a few points between
  configurations are not significant (`intervals.md`).

## Changes since the previous version

- Brands are now scored on all 33 videos instead of the 13 original ones, for all three models. The reference is new: it pools what the
  three models reported instead of what gpt-6-luna alone had found, and a person signed every row on 2026-12-28 (159 rows). The person
  kept every proposed verdict. The brand tables of v1.0 and v1.1 cannot be compared with this one.
- A brand is scored by its name in the video, not by where the model saw it: a model that names a brand that is in the video
  counts as right even when it points at the wrong item. The person noted one such case: in `v09044g40000c5m6nbrc77ud9rlcedv0`
  gemini-3.5-flash-lite also read "NIKE" on a sweatshirt that says something else; the real logo is on a sock.
- The time of gemini-3.1-flash-lite, "not measured" in v1.1, comes from a separate run on 27 December (`runs/`).
- The videos, the shot labels, the split and the shot runs are those of v1.1, so the shot scores are the same.
- `intervals.md` now also has 95 % intervals for the brands.

## Shots, all labelled videos (33 videos, 161 attempts)

| Configuration | P / R / F1 | Made/missed | Shooter | Release error |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.938 / 0.938 / **0.938** | 90 % | 91 % | 0.06 s |
| gpt-6-luna, detection only | 0.894 / 0.944 / **0.918** | 60 % | 76 % | 0.16 s |
| gemini-3.5-flash-lite, 3 stages | 0.886 / 0.776 / **0.828** | 66 % | 89 % | 0.13 s |
| gemini-3.1-flash-lite, 3 stages | 0.658 / 0.907 / **0.762** | 59 % | 84 % | 0.16 s |
| gpt-6-luna, real-time path on AWS (deployed) | 0.963 / 0.969 / **0.966** | 92 % | 91 % | 0.06 s |

## Shots, test videos only (22 videos, 89 attempts; never used for tuning)

| Configuration | P / R / F1 | Made/missed | Shooter | Release error |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.931 / 0.910 / **0.920** | 90 % | 86 % | 0.08 s |
| gpt-6-luna, detection only | 0.891 / 0.921 / **0.906** | 56 % | 89 % | 0.19 s |
| gemini-3.5-flash-lite, 3 stages | 0.850 / 0.764 / **0.805** | 64 % | 82 % | 0.14 s |
| gemini-3.1-flash-lite, 3 stages | 0.678 / 0.899 / **0.773** | 58 % | 81 % | 0.19 s |
| gpt-6-luna, real-time path on AWS (deployed) | 0.955 / 0.955 / **0.955** | 92 % | 93 % | 0.07 s |

## Tokens, cost, time, errors

| Configuration | Videos run | Tokens in / out | Cost per video | Time per video, median / p95 | Failed runs, repeated until done |
|---|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 33 | 3,205,618 / 384,179 | $0.0154 | 58 / 282 s | 0 |
| gpt-6-luna, detection only | 33 | 1,227,505 / 188,368 | $0.0066 | 40 / 199 s | 0 |
| gemini-3.5-flash-lite, 3 stages | 33 | 7,681,167 / 100,300 | $0.0767 | 18 / 56 s (15 videos) | 13 |
| gemini-3.1-flash-lite, 3 stages | 33 | 10,330,785 / 147,370 | $0.0847 | 39 / 316 s (21 videos) | 22 |
| gpt-6-luna, real-time path on AWS (deployed) | 33 | – | $0.0166 | 37 / 80 s | 0 |

Time is the model time of one video processed on its own (segments one after another), without the last, short step that links the
shooters (median 4 s in the gemini-3.1 timing run); in the real-time row it is wall time on the partner's server. The Gemini key is on
the free tier, whose limits make requests wait: only times of runs without such waits are given (with their number of videos). Those of
gemini-3.1 come from a separate run on 27 December, one video at a time (`benchmark/v1.2/runs/gemini-3.1-flash-lite_times_2026-12-27.json`). It keeps the waits for a
slow or overloaded Gemini service, two of the 33 videos got no result in it, and the runs at the limit were mostly the longer videos, so
its median is on shorter ones. In the scored runs nearly all failed Gemini runs are refusals for exceeding the limit (the others: three
timeouts and one unavailable service), and every video got a result from every
configuration. Prices: `config/pricing.yaml`; the free tier was not billed, the cost is what the same tokens cost at the paid price.

## Brands (33 videos, 126 brands)

| Model | P / R / F1 | Right / wrong / not clear | Tokens in / out | Cost per video |
|---|---|---|---|---|
| gpt-6-luna | 0.880 / 0.873 / **0.876** | 110 / 15 / 5 | 852,032 / 142,826 | $0.0047 |
| gemini-3.5-flash-lite | 0.972 / 0.556 / **0.707** | 70 / 2 / 0 | 1,324,049 / 41,018 | $0.0151 |
| gemini-3.1-flash-lite | 0.974 / 0.595 / **0.739** | 75 / 2 / 5 | 1,324,049 / 46,862 | $0.0122 |

Reference: `ground_truth/brands.csv` (a copy is in `labels/`), 159 rows: every brand that any of the 3 models reported in a video, without platform
watermarks and low-confidence guesses, judged from the pictures. 159 verdicts were first proposed by Claude, which is not one of the
compared models, then checked and signed by a person. Recall is against what the 3 models found
together: a brand all of them missed is not counted. "Not clear" brands cannot be made out on the pictures and are left out of P, R and F1.
