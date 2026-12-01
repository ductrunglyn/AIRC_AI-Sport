"""Juggling (keepy-uppy) counting: touches, ground contacts and streaks from a tracked ball.

`events` and `evaluate` are pure numpy and run offline. `tracking` needs `ultralytics` (a pretrained detector used
as is, with no training) and is imported only by the scripts that run it.
"""
