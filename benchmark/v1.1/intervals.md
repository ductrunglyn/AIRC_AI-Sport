# Intervals for benchmark v1.1

Written by `scripts/benchmark_intervals.py`: paired bootstrap, 10,000 draws over the 31 sources of the 33 labelled videos. The scores are those of `results.json`.

A difference is clear when its interval does not contain 0. The intervals cover the choice of videos, not that a model asked
twice can answer differently: every configuration was run once.

| Configuration | F1 (95 % interval) | Made/missed (95 % interval) | F1 minus default | Made/missed minus default |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.938 (0.889–0.973) | 90% (84%–95%) | – | – |
| gpt-6-luna, detection only | 0.918 (0.857–0.963) | 60% (50%–68%) | -0.019 (-0.047 to +0.001), not clear | -30 points (-39 to -22), clear |
| gemini-3.5-flash-lite, 3 stages | 0.828 (0.758–0.881) | 66% (59%–74%) | -0.110 (-0.181 to -0.055), clear | -24 points (-31 to -16), clear |
| gemini-3.1-flash-lite, 3 stages | 0.762 (0.721–0.807) | 59% (50%–67%) | -0.175 (-0.224 to -0.116), clear | -31 points (-41 to -20), clear |
| gpt-6-luna, real-time path on AWS (deployed) | 0.966 (0.935–0.988) | 92% (86%–97%) | +0.028 (+0.008 to +0.054), clear | +2 points (-2 to +6), not clear |
