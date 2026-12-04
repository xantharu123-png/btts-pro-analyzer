"""Only real, same-regime native counter pairs may describe a recent window."""

from copy import deepcopy

import pytest

import live_recent_pressure as assessment
from live_recent_pressure import recent_pressure
from test_live_football_source import native


def _detail(minute, *, phase="2H", extra=None, home=(1.3, 3, 7, 4), away=(0.4, 2, 5, 2)):
    row = native()
    row["fixture"]["date"] = "2026-11-23T18:00:00+00:00"
    row["fixture"]["status"].update(short=phase, elapsed=minute, extra=extra)
    row["events"].pop()  # No red card unless a test supplies one.
    for group in row["statistics"]:
        xg, on_target, shots, corners = home if group["team"]["id"] == 1 else away
        group["statistics"] = [
            {"type": "expected_goals", "value": str(xg) if xg is not None else None},
            {"type": "Shots on Goal", "value": on_target},
            {"type": "Total Shots", "value": shots},
            {"type": "Corner Kicks", "value": corners},
            {"type": "Red Cards", "value": None},
            {"type": "Ball Possession", "value": "90%"},
            {"type": "Dangerous Attacks", "value": 100},
        ]
    return row


def _field(row, team, name):
    group = next(g for g in row["statistics"] if g["team"]["id"] == team)
    return next(f for f in group["statistics"] if f["type"] == name)


def _event(row, kind, minute):
    if kind == "goal":
        row["goals"]["home"] += 1
        row["events"].append({"time": {"elapsed": minute}, "team": {"id": 1},
                              "type": "Goal", "detail": "Normal Goal"})
    else:
        _field(row, 2, "Red Cards")["value"] = 1
        row["events"].append({"time": {"elapsed": minute}, "team": {"id": 2}, "player": {"id": 9},
                              "type": "Card", "detail": "Red Card"})


def test_five_to_ten_playing_minutes_use_the_nearest_eligible_prior_clock():
    current = _detail(65, home=(1.55, 5, 10, 5))
    previous = [_detail(54), _detail(55), _detail(59), _detail(62, home=(1.4, 4, 8, 4))]
    window = recent_pressure(current, previous)
    assert {k: v for k, v in window.items() if k != "deltas"} == {
        "minutes": 6, "from_minute": 59, "from_extra": 0, "to_minute": 65, "to_extra": 0,
    }
    assert window["deltas"] == {"xg": pytest.approx((0.25, 0)), "on_target": (2, 0),
                                "shots": (3, 0), "corners": (1, 0)}
    assert recent_pressure(current, [_detail(55)])["minutes"] == 10
    assert recent_pressure(current, [_detail(60)])["minutes"] == 5
    assert recent_pressure(current, [_detail(54), _detail(61)]) is None
    assert recent_pressure(current, ()) is None


def test_explicit_zero_is_distinct_from_missing_or_invalid_bilateral_counters():
    baseline = _detail(58, home=(0.0, 0, 0, 0), away=(0.0, 0, 0, 0))
    current = _detail(64, home=(0.0, 0, 0, 0), away=(0.0, 0, 0, 0))
    assert recent_pressure(current, [baseline])["deltas"] == {
        "xg": (0.0, 0.0), "on_target": (0, 0), "shots": (0, 0), "corners": (0, 0),
    }
    for stat, raw in (("expected_goals", None), ("Shots on Goal", True),
                      ("Total Shots", "0"), ("Corner Kicks", -1)):
        _field(baseline, 2, stat)["value"] = raw
    assert recent_pressure(current, [baseline]) is None


def test_missing_duplicate_or_corrected_fields_are_not_substituted_by_other_stats():
    baseline = _detail(58)
    middle = _detail(61, home=(1.1, 3, 8, 4))  # xG was revised down before rising again.
    current = _detail(64, home=(1.5, 4, 9, 6))
    baseline["statistics"][0]["statistics"].append({"type": "Shots on Goal", "value": 2})
    _field(middle, 1, "Corner Kicks")["value"] = None
    assert recent_pressure(current, [baseline, middle])["deltas"] == {"shots": (2, 0)}


def test_conflicting_shot_deltas_do_not_prove_pressure_but_other_metrics_still_count():
    baseline = _detail(58)
    current = _detail(64, home=(1.5, 5, 8, 5))  # One new shot cannot be two new on-target shots.
    window = recent_pressure(current, [baseline])
    assert window["deltas"] == {"xg": pytest.approx((0.2, 0)), "corners": (1, 0)}


@pytest.mark.parametrize("change", [
    lambda row: row["fixture"].update(id=82),
    lambda row: row["fixture"].pop("date"),
    lambda row: row["league"].update(id=40),
    lambda row: row.update(teams={"home": row["teams"]["away"], "away": row["teams"]["home"]}),
    lambda row: row["statistics"][1].update(fixture_id=82),
    lambda row: row["statistics"][0]["team"].update(id=3),
    lambda row: row["events"][0].update(fixture_id=82),
    lambda row: row["goals"].update(home=2),
    lambda row: row.pop("events"),
])
def test_unbound_or_unverified_intervening_observations_are_not_bridged(change):
    older = _detail(57)
    middle = _detail(62)
    change(middle)
    assert recent_pressure(_detail(65), [older, middle]) is None


def test_halves_break_the_window_but_first_half_added_time_counts_as_playing_time():
    baseline = _detail(42, phase="1H")
    explicit = _detail(45, phase="1H", extra=2)
    packed = _detail(47, phase="1H")
    assert recent_pressure(explicit, [baseline]) == recent_pressure(packed, [baseline])
    assert recent_pressure(explicit, [baseline])["minutes"] == 5
    assert recent_pressure(explicit, [baseline])["to_extra"] == 2
    assert recent_pressure(_detail(49), [baseline]) is None
    halftime = deepcopy(explicit)
    halftime["fixture"]["status"].update(short="HT", extra=None)
    assert recent_pressure(halftime, [baseline]) is None


@pytest.mark.parametrize("kind", ["goal", "red"])
def test_score_and_manpower_must_not_change_inside_window(kind):
    baseline, current = _detail(58), _detail(65)
    _event(current, kind, 60)
    assert recent_pressure(current, [baseline]) is None
    _event(baseline, kind, 58)
    assert recent_pressure(current, [baseline]) is None  # Even a corrected timeline isn't a clean baseline.
    current["events"][-1]["time"]["elapsed"] = 58
    assert recent_pressure(current, [baseline]) is None  # At the boundary the provider's stat/event order is unknown.
    current["events"][-1]["time"]["elapsed"] = baseline["events"][-1]["time"]["elapsed"] = 57
    assert recent_pressure(current, [baseline])["minutes"] == 7


def test_status_is_collecting_until_a_valid_complete_window_exists():
    current = _detail(65, home=(1.5, 4, 8, 4))
    assert assessment.assess_recent_pressure(current, ()) == (None, "collecting")
    assert assessment.assess_recent_pressure(current, [_detail(62)]) == (None, "collecting")
    window, status = assessment.assess_recent_pressure(current, [_detail(59)])
    assert status == "ready" and window["minutes"] == 6
    assert window["deltas"]["shots"] == (1, 0)
    assert window == recent_pressure(current, [_detail(59)])


@pytest.mark.parametrize("kind", ["goal", "red", "var_correction", "half"])
def test_verified_change_restarts_collection_without_joining_two_regimes(kind):
    baseline, current = _detail(58), _detail(65)
    if kind == "half":
        baseline, current = _detail(44, phase="1H"), _detail(50)
    elif kind == "var_correction":
        # The valid provider snapshot no longer contains the previously credited goal.
        _event(baseline, "goal", 57)
    else:
        _event(current, kind, 60)
    assert assessment.assess_recent_pressure(current, [baseline]) == (None, "collecting")
    assert recent_pressure(current, [baseline]) is None


def test_fixture_mismatch_and_malformed_history_are_not_reported_as_waiting():
    alien, current = _detail(59), _detail(65)
    alien["fixture"]["id"] = 2
    assert assessment.assess_recent_pressure(current, [_detail(58), alien]) == (None, "inconsistent")
    assert assessment.assess_recent_pressure(current, {"minute": 59}) == (None, "inconsistent")


def test_missing_metric_is_distinguished_from_malformed_or_contradictory_counters():
    baseline, current = _detail(58), _detail(65, home=(1.5, 4, 8, 5))
    _field(baseline, 2, "Corner Kicks")["value"] = None
    assert assessment.assess_recent_pressure(current, [baseline]) == (None, "missing_stats")
    assert set(recent_pressure(current, [baseline])["deltas"]) == {"xg", "on_target", "shots"}
    _field(baseline, 2, "Corner Kicks")["value"] = -1
    assert assessment.assess_recent_pressure(current, [baseline]) == (None, "inconsistent")
    _field(baseline, 2, "Corner Kicks")["value"] = 2
    middle = _detail(62, home=(1.1, 3, 7, 4))
    assert assessment.assess_recent_pressure(current, [baseline, middle]) == (None, "inconsistent")
    assert recent_pressure(current, [baseline, middle])["deltas"]["shots"] == (1, 0)


def test_inconsistent_shot_delta_cannot_be_published_but_keeps_v2_partial_observation():
    baseline, current = _detail(58), _detail(64, home=(1.5, 5, 8, 5))
    assert assessment.assess_recent_pressure(current, [baseline]) == (None, "inconsistent")
    assert set(recent_pressure(current, [baseline])["deltas"]) == {"xg", "corners"}


@pytest.mark.parametrize("missing", ["cards", "away-stats"])
def test_unreported_card_counts_or_team_statistics_are_missing_not_contradictory(missing):
    baseline, current = _detail(58), _detail(65)
    if missing == "cards":
        current["statistics"][0]["statistics"] = [
            s for s in current["statistics"][0]["statistics"] if s["type"] != "Red Cards"
        ]
    else:
        current["statistics"] = current["statistics"][1:]
    assert assessment.assess_recent_pressure(current, (baseline,)) == (None, "missing_stats")
    assert recent_pressure(current, (baseline,)) is None
