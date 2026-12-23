# Intervals for benchmark v1.0

Written by `scripts/benchmark_intervals.py`: paired bootstrap, 10,000 draws over the 27 sources of the 28 labelled videos. The scores are those of `results.json`.

A difference is clear when its interval does not contain 0. The intervals cover the choice of videos, not that a model asked
twice can answer differently: every configuration was run once.

| Configuration | F1 (95 % interval) | Made/missed (95 % interval) | F1 minus default | Made/missed minus default |
|---|---|---|---|---|
| gpt-6-luna, 3 stages (default) | 0.935 (0.880–0.973) | 89% (82%–95%) | – | – |
| gpt-6-luna, detection only | 0.916 (0.848–0.964) | 59% (49%–69%) | -0.019 (-0.050 to +0.003), not clear | -30 points (-39 to -21), clear |
| gemini-3.5-flash-lite, 3 stages | 0.844 (0.775–0.892) | 65% (57%–74%) | -0.091 (-0.157 to -0.041), clear | -24 points (-31 to -14), clear |
| gemini-3.1-flash-lite, 3 stages | 0.771 (0.731–0.812) | 62% (54%–70%) | -0.165 (-0.207 to -0.108), clear | -27 points (-36 to -16), clear |
| gpt-6-luna, real-time path on AWS (deployed) | 0.968 (0.934–0.992) | 92% (85%–97%) | +0.032 (+0.013 to +0.061), clear | +3 points (-2 to +7), not clear |
