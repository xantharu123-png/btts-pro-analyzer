"""The prospective checkpoint is fixed by kickoff week, not by settlement."""

from datetime import date, timedelta
import json

import pytest

from corner_joint_review import KEYS


def _row(game, week=0):
    day = date(2027, 1, 1) + timedelta(weeks=week)  # Friday in 2026-W53.
    home = {k: (0.4 if "_HOME_UNDER_" in k else 0.1) for k in KEYS}
    away = {k: (0.4 if "_AWAY_UNDER_" in k else 0.1) for k in KEYS}
    return dict(
        fixture=game,
        day=day.isoformat(),
        final=[0, 2, 6, 3],
        state=home,
        v1=away,
        raw=away.copy(),
    )


def _trial():
    return [_row(w * 100 + i + 1, w) for w in range(8) for i in range(12 + w % 2)]


def _report(rows, today="2027-02-22"):
    from corner_tempo_metrics import summarize

    return summarize(rows, today=today)


def test_all_eight_lines_scored_but_first_in_pilot_order_breaks_top_tie():
    row = _row(1)
    row["state"] = dict.fromkeys(reversed(KEYS), 0.2)
    row["final"] = [0, 0, 6, 3]
    report = _report([row, dict(_row(2), final=None)])
    assert (report["fixtures"], report["settled"], report["pending"]) == (2, 1, 1)
    # Only the two HOME_UNDER cuts win. The first key in pilot order is HOME_UNDER_9_5.
    assert report["overall"]["CORNERS"]["state"] == pytest.approx(
        dict(n=1, hits=1, brier=0.19, log_loss=0.5697171415941824)
    )
    assert report["overall"]["GOALS"]["state"] == pytest.approx(
        dict(n=1, hits=0, brier=0.04, log_loss=0.2231435513142097)
    )
    row["final"] = [2, 1, 6, 4]  # OVER_9 and UNDER_10 both win, not UNDER_9.
    corners = _report([row])["overall"]["CORNERS"]["state"]
    assert corners["hits"] == 0 and corners["brier"] == pytest.approx(0.19)


def test_exactly_fifty_per_block_and_finish_of_eighth_week_required_per_family():
    rows = _trial()
    assert _report(rows, "2027-02-21")["verdict"]["CORNERS"] == "pending"
    result = _report(rows)
    assert result == _report(rows[::-1])
    assert result["blocks"][0]["weeks"] == [
        "2026-W53",
        "2027-W01",
        "2027-W02",
        "2027-W03",
    ]
    assert [b["settled"] for b in result["blocks"]] == [50, 50]
    assert result["verdict"] == {"CORNERS": "passed", "GOALS": "failed"}
    # Two correct probabilities improve from 0.1 to 0.4, two wrong from 0.4 to 0.1.
    for other in ("v1", "raw"):
        gain = result["brier_gain"]["CORNERS"][other]
        assert gain["mean"] == pytest.approx(0.15)
        assert gain["ci95"] == pytest.approx([0.15, 0.15])
    assert _report(rows[1:])["verdict"]["CORNERS"] == "insufficient"


def test_under_ten_and_a_half_precedes_over_nine_and_a_half_in_pilot_order():
    row = _row(1)
    row["state"].update(CORNERS_HOME_UNDER_9_5=0.1, CORNERS_HOME_OVER_9_5=0.4)
    # Nine corners: only one of the two tied lines wins.
    assert _report([row])["overall"]["CORNERS"]["state"]["hits"] == 1


def test_a_week_with_only_conflicts_cannot_be_replaced_by_a_later_one():
    rows = [_row(5555, -1) | {"excluded": True}] + _trial()
    result = _report(rows)
    assert result["blocks"][0]["weeks"][0] == "2026-W52"
    assert result["blocks"][0]["settled"] == 37
    assert result["verdict"]["CORNERS"] == "insufficient"


def test_no_weeks_or_unsettled_only_is_not_a_negative_outcome():
    for rows in ([], [dict(_row(1), final=None)]):
        data = _report(rows)
        assert data["verdict"]["GOALS"] == "pending"
        assert data["overall"]["GOALS"]["raw"] == dict(
            n=0, hits=0, brier=None, log_loss=None
        )
        json.dumps(data, allow_nan=False)


def test_pending_week_reserves_its_slot_and_later_results_cannot_reopen_checkpoint():
    rows = _trial()
    outside = dict(_row(9999, 8), final=None)
    assert _report([outside, *rows])["verdict"]["CORNERS"] == "passed"
    open_game = dict(_row(9997, 0), final=None)
    assert _report([open_game, *rows])["verdict"]["CORNERS"] == "pending"
    inside = dict(_row(9998, -1), final=None)
    data = _report([inside, *rows])
    assert data["blocks"][0]["weeks"][0] == "2026-W52"
    assert data["blocks"][0]["pending"] == 1
    assert data["verdict"]["CORNERS"] == "pending"
    assert data["brier_gain"]["CORNERS"] == {}


@pytest.mark.parametrize("competitor,block", [("v1", 0), ("raw", 1)])
def test_top_tie_in_either_block_vetoes_otherwise_better_scores(competitor, block):
    rows = _trial()
    for row in rows[50 * block : 50 * (block + 1)]:
        row[competitor] = dict.fromkeys(KEYS, 0.2)
    data = _report(rows)
    scores = data["blocks"][block]["scores"]["CORNERS"]
    assert scores["state"]["hits"] == scores[competitor]["hits"] == 50
    assert scores["state"]["brier"] < scores[competitor]["brier"]
    assert data["verdict"]["CORNERS"] == "failed"


def test_worse_log_loss_in_one_block_vetoes_better_hits_and_brier():
    rows = _trial()
    rows[0]["state"].update(CORNERS_HOME_UNDER_9_5=1e-60, CORNERS_HOME_UNDER_10_5=1e-60)
    data = _report(rows)
    scores = data["blocks"][0]["scores"]["CORNERS"]
    assert scores["state"]["hits"] > scores["raw"]["hits"]
    assert scores["state"]["log_loss"] > scores["raw"]["log_loss"]
    assert data["brier_gain"]["CORNERS"]["raw"]["ci95"][0] > 0
    assert data["verdict"]["CORNERS"] == "failed"


def test_two_bad_weeks_prevent_pass_even_if_both_blocks_improve_on_average():
    rows = _trial()
    for row in rows:
        if row["day"] in ("2027-01-01", "2027-01-29"):
            row["final"] = [2, 0, 3, 6]
    data = _report(rows)
    for block in data["blocks"]:
        scores = block["scores"]["CORNERS"]
        assert scores["state"]["hits"] == 38
        assert scores["state"]["brier"] < scores["raw"]["brier"]
        assert scores["state"]["log_loss"] < scores["raw"]["log_loss"]
    gain = data["brier_gain"]["CORNERS"]["raw"]
    assert gain["mean"] == pytest.approx(0.078)
    assert gain["ci95"][0] < 0
    assert data["verdict"]["CORNERS"] == "failed"


def test_duplicate_or_incomplete_pairs_are_never_counted():
    row = _row(1)
    with pytest.raises(ValueError):
        _report([row, row])
    with pytest.raises(ValueError):
        _report([dict(row, final=[0, 2, 6])])
    with pytest.raises(ValueError):
        _report([dict(row, raw={})])
