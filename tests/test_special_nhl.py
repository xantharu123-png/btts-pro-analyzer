"""Pre-match NHL player points: only verified appearances before decision time."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import special_nhl as model

NOW = datetime(2026, 12, 28, 16, tzinfo=timezone.utc)


def test_no_forecast_for_non_nhl_or_undated_rows():
    wrong = SimpleNamespace(sport="Fußball", fixture_source="NHL")
    other = SimpleNamespace(sport="Eishockey", fixture_source="DEL")
    invalid = SimpleNamespace(sport="Eishockey", fixture_source="NHL")
    assert model.player_points([wrong, other, invalid], now=NOW) == {}
    assert model.player_points([], now=NOW.replace(tzinfo=None)) == {}


def test_estimates_by_role_and_prior_ice_time():
    assert 0 < model._probability("F", 13.5) < model._probability("F", 15) < model._probability("F", 20) < 1
    assert model._probability("F", 19) != model._probability("D", 19)


@pytest.mark.parametrize("role, minutes", [("G", 20), ("F", float("nan")), ("D", 0), ("F", -10)])
def test_no_assumption_for_missing_role_or_invalid_duration(role, minutes):
    assert model._probability(role, minutes) is None


def _receipt(days, seconds=1080, *, group="forwards", name="Lucas Beispiel", ident=100):
    date = NOW - timedelta(days=days)
    game = f"nhl:ice_hockey:{2026020010 - days}"
    home, away = "nhl:ice_hockey:team:6", "nhl:ice_hockey:team:8"
    p = dict(player_id=f"nhl:ice_hockey:player:{ident}", total_seconds=seconds, source_group=group, role="skater")
    native = {group: [{"playerId": ident, "name": {"default": name}}]}
    return date + timedelta(hours=4), game, {
        "scope": {"game_type": 2},
        "event": dict(scheduled_start=date.isoformat(), status="completed", event_key=game,
                      home_id=home, away_id=away),
        "native": {"playerByGameStats": {"homeTeam": native}},
        "data": {"total_toi_scope": "whole_game", "terminal_phase": "REG", "teams": {
            home: {"missing_groups": [], "players": [p]},
            away: {"missing_groups": [], "players": []},
        }},
    }


def _project(rows):
    return model._points(rows, NOW + timedelta(hours=1), NOW, "nhl:ice_hockey:team:6", "nhl:ice_hockey:team:8")


def test_later_receipt_and_duplicate_do_not_complete_history():
    rows = [_receipt(i) for i in range(1, 5)]
    late = (NOW + timedelta(minutes=1), *_receipt(5)[1:])
    assert not _project(rows + rows + [late])
    rows.append(_receipt(5))
    point, = _project(rows + [_receipt(6, 0)])
    assert (point.player_id, point.side, point.role, point.name) == (100, "HOME", "Stürmer", "Lucas Beispiel")
    assert point.minutes == 18
    assert point.probability == pytest.approx(695 / 1183)


@pytest.mark.parametrize("last", [
    _receipt(1, 0), _receipt(1, group="defense"), _receipt(1, ident=101),
    _receipt(1, name=""), _receipt(1, name="Single"), _receipt(46),
])
def test_no_positive_projection_for_incomplete_or_ambiguous_evidence(last):
    assert not _project([last, *(_receipt(i) for i in range(2, 6))])


def test_stopped_playing_or_role_changed_does_not_carry_old_estimate():
    history = [_receipt(i) for i in range(2, 7)]
    assert not _project([*history, _receipt(1, group="defense")])
    assert not _project([*history, _receipt(1, ident=101)])


def test_optional_native_name_is_replayable_and_old_receipts_are_unchanged():
    from context_sources.nhl import _native

    def project(player):
        body = {"playerByGameStats": {"homeTeam": {"forwards": [player]}}}
        saved = _native(body)
        assert _native(saved) == saved
        return saved["playerByGameStats"]["homeTeam"]["forwards"][0]

    original = {"playerId": 123, "toi": "12:00"}
    assert project(original) == original
    named = {**original, "name": {"default": "J. Beispiel", "fr": "J. Exemple"}}
    assert project(named) == {**original, "name": {"default": "J. Beispiel"}}
    assert project({**original, "name": {"default": "x" * 150}}) == original
    assert project({**original, "name": {"unexpected": True}}) == original


def test_point_uses_snapshot_input_cutoff_not_later_model_clock(monkeypatch):
    import team_sport_forecasts as src

    signal = SimpleNamespace(source="team_sport_research", fixture_source="NHL", competition="NHL")
    cutoff = NOW - timedelta(hours=1)
    row = {
        "input_cutoff_at": cutoff.isoformat(),
        "provider_event_id": "2026020015",
        "team_sport_snapshot": {"team_sport_forecast": {
            "provider": "NHL", "sport": "ice_hockey", "home_id": "6", "away_id": "8",
            "starts_at": (NOW + timedelta(hours=1)).isoformat(), "modeled_at": NOW.isoformat(),
        }},
    }
    monkeypatch.setattr(src, "research_signal_row", lambda _: row)
    monkeypatch.setattr(src, "valid_research_row", lambda *args, **kwargs: True)
    assert model._fixture(signal, NOW)[1] == cutoff
    row["input_cutoff_at"] = (NOW + timedelta(seconds=1)).isoformat()
    assert model._fixture(signal, NOW) is None


def test_missing_latest_roster_does_not_reuse_old_player():
    rows = [_receipt(i) for i in range(1, 7)]
    rows[0][2]["data"]["teams"]["nhl:ice_hockey:team:6"]["missing_groups"] = ["forwards"]
    assert not _project(rows)


def test_identical_initial_and_surname_are_not_a_unique_label():
    rows = [_receipt(i, name="J. Beispiel") for i in range(1, 7)]
    duplicate = _receipt(1, name="J. Beispiel", ident=101)[2]
    item = rows[0][2]
    team = "nhl:ice_hockey:team:6"
    item["data"]["teams"][team]["players"].extend(duplicate["data"]["teams"][team]["players"])
    item["native"]["playerByGameStats"]["homeTeam"]["forwards"].extend(
        duplicate["native"]["playerByGameStats"]["homeTeam"]["forwards"]
    )
    assert not _project(rows)


def test_prior_id_only_is_usable_with_new_named_appearance_but_not_the_reverse():
    rows = [_receipt(i, name="") for i in range(2, 6)]
    p, = _project([*rows, _receipt(1, name="Alex Example")])
    assert p.name == "Alex Example"
    rows = [_receipt(i) for i in range(2, 6)]
    assert not _project([*rows, _receipt(1, name="")])
