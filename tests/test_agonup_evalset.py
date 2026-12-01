"""Short display codes of the evaluation videos."""

from bball_bench.agonup.evalset import short_id


def test_short_codes():
    assert short_id("v09044g40000c5m6nbrc77ud9rlcedv0") == "c5m6nb"
    assert short_id("v0f044gc0000ch0h30jc77u3rqs89t00") == "ch0h30"
    assert short_id("2aoboraxtrfdpn4xqc6jqvadqi9zkuyhq0uqmayq") == "uqmayq"
    assert short_id("2aoboraxtrfdpn4xqc6jqvr10ckce2zl6nafqqmm") == "afqqmm"     # same 21-char prefix as above
    assert short_id("kyrie_irving_crossing_up_the_usa_team_-_720p") == "kyriei"
    assert short_id("snaptik.vn_7503560712019643655") == "snapti"
