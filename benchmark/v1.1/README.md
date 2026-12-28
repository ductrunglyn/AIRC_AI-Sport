# Sport/Brand benchmark v1.1

Built 2026-12-24 by `scripts/build_benchmark.py`. Every number below is also in `results.json`; the frozen set (videos and
labels by SHA-256, source, split) is in `dataset.json`, a copy of the labels in `labels/`. Check it with `python scripts/build_benchmark.py --version 1.1 --check`.

- **33 videos** in the set. All have labels verified by a person (161 attempts). The labels of 5 of them were first filled in
  from the frames by Claude, which is not one of the compared models, then checked and signed by the person named in `verified_by`.
- **Split v2** (`config/split_v2.yaml`): 11 tuning and 22 test videos; no account, venue or series is in both.
- A predicted attempt is right when its release is within 1 s of a labelled one. Small sample: differences of a few points between
  configurations are not significant (`intervals.md`).

## Changes since the previous version

- The 5 videos that had no labels in v1.0 (`first_try_guys…`, `night_shift…`, `taking_on…`, `the_last_one…`, `the_pass…`) have
  them now: 33 scored videos instead of 28, 161 attempts instead of 140. The set and the split are the same.
- The runs are those of v1.0 (`../v1.0/runs` and `analysis_results_models`), except the two Gemini runs of `the_last_one…`. That
  file is AV1, which the OpenCV of the machine that ran Gemini cannot decode: both models were asked about it without a single
  picture and answered "no attempts". Both were run again with its 72 pictures, the same as gpt-6-luna was given. The other 97
  runs of single videos were checked: each was sent its pictures. The real-time path ran on the test server, which decodes this file.
- v1.0 did not score that video, so its accuracy tables stand. Its token and cost totals are 3 to 4 % too low for Gemini.
- Since then a video that OpenCV cannot decode is read from an H.264 copy, and one without a readable frame is refused instead of
  being sent to a model.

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
| gemini-3.1-flash-lite, 3 stages | 33 | 10,330,785 / 147,370 | $0.0847 | not measured | 22 |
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
