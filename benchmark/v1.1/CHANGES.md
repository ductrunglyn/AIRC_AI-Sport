- The 5 videos that had no labels in v1.0 (`first_try_guys…`, `night_shift…`, `taking_on…`, `the_last_one…`, `the_pass…`) have
  them now: 33 scored videos instead of 28, 161 attempts instead of 140. The set and the split are the same.
- The runs are those of v1.0 (`../v1.0/runs` and `analysis_results_models`), except the two Gemini runs of `the_last_one…`. That
  file is AV1, which the OpenCV of the machine that ran Gemini cannot decode: both models were asked about it without a single
  picture and answered "no attempts". Both were run again with its 72 pictures, the same as gpt-6-luna was given. The other 97
  runs of single videos were checked: each was sent its pictures. The real-time path ran on the test server, which decodes this file.
- v1.0 did not score that video, so its accuracy tables stand. Its token and cost totals are 3 to 4 % too low for Gemini.
- Since then a video that OpenCV cannot decode is read from an H.264 copy, and one without a readable frame is refused instead of
  being sent to a model.
