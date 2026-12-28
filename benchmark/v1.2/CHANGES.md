- Brands are now scored on all 33 videos instead of the 13 original ones, for all three models. The reference is new: it pools what the
  three models reported instead of what gpt-6-luna alone had found, and a person signed every row on 2026-12-28 (159 rows). The person
  kept every proposed verdict. The brand tables of v1.0 and v1.1 cannot be compared with this one.
- A brand is scored by its name in the video, not by where the model saw it: a model that names a brand that is in the video
  counts as right even when it points at the wrong item. The person noted one such case: in `v09044g40000c5m6nbrc77ud9rlcedv0`
  gemini-3.5-flash-lite also read "NIKE" on a sweatshirt that says something else; the real logo is on a sock.
- The time of gemini-3.1-flash-lite, "not measured" in v1.1, comes from a separate run on 27 December (`runs/`).
- The videos, the shot labels, the split and the shot runs are those of v1.1, so the shot scores are the same.
- `intervals.md` now also has 95 % intervals for the brands.
