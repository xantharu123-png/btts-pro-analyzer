"""Same offline, regulation-time market choice for the live tab and the timer."""

from football_recommendations import live_football_candidate


def _live_closed_window(fixture):
    """A current scoreboard can establish a closed model window, even without xG."""
    from live_market_comparison import MIN_PUBLIC_LIVE_MINUTE
    from redcard_events import period_clock, score_pair
    status = fixture["fixture"]["status"]
    phase, minute = status.get("short"), status.get("elapsed")
    extra = status.get("extra")
    extra = 0 if extra is None else extra
    if score_pair(fixture.get("goals")) is None:
        return "Spielstand unklar"
    if phase in ("INT", "SUSP"):
        return "Spiel unterbrochen – kein neuer Tipp"
    if phase in ("ET", "BT", "P"):
        if type(minute) is not int or not 90 <= minute <= 130 or type(extra) is not int or not 0 <= extra <= 40:
            return "Spielzeit unklar"
        return "Elfmeterschießen – kein neuer Tipp" if phase == "P" else "Verlängerung – kein neuer Tipp"
    if period_clock(phase, minute, extra) is None:
        return "Spielzeit unklar"
    if phase == "1H" and minute < MIN_PUBLIC_LIVE_MINUTE:
        return "Noch zu früh für einen Live-Tipp"
    if phase == "2H" and minute >= 90:
        return "Keine neuen Tipps ab Minute 90"
    return None


def _live_analysis_gap(fixture):
    """Explain an observable missing input, never guess why a provider withheld it."""
    from live_football_board import MISSING_XG_REASON, native_stat_pairs
    from live_recent_pressure import assess_recent_pressure

    if fixture["fixture"]["status"].get("short") == "HT":
        return "Halbzeit – kein neuer Live-Trend"
    if fixture.get("statistics") == []:
        return "Noch keine Live-Statistik"
    # Read only the current fixture's own rows. Another game's data, a missing
    # detail packet, or an incomplete model output cannot establish missing xG.
    fid = fixture["fixture"]["id"]
    pairs = native_stat_pairs(fixture, fid)
    phase_status = None
    if isinstance(fixture.get("statistics"), list) and isinstance(fixture.get("events"), list):
        _, phase_status = assess_recent_pressure(fixture, ())
        if phase_status == "inconsistent":
            return "Live-Daten passen nicht zusammen"
    if pairs is not None and None in pairs["xg"]:
        return MISSING_XG_REASON
    if phase_status == "missing_stats":
        return "Live-Statistik unvollständig"
    return "Kein verlässlicher Live-Tipp"


def _assess_live_fixture(fixture, ordinary, dismissal, *, age, freemode, recent_window=None,
                         phase_status="collecting"):
    """One automatic regulation market, ranked on the information in this live game.

    The specialist's raw next-goal probability is not a comparable lift. Its
    manual research view is unchanged; the ticker uses one joint distribution.
    """
    from live_football_source import confirmed_live_dismissals
    from live_football_board import live_percent, native_stat_pairs
    from live_market_comparison import (
        LIVE_ONLY_MODEL_VERSION, LIVE_PHASE_MODEL_VERSION, LIVE_ANCHOR_MODEL_VERSION,
        anchor_scope, compare_public_anchor,
        compare_live_markets, compare_recent_phase_markets, display_market,
    )
    from live_tip_surface import live_snapshot_fields
    from redcard_events import score_pair
    from football_recommendations import LIVE_MAX_AGE_SECONDS

    if type(age) not in (int, float) or not 0 <= age <= LIVE_MAX_AGE_SECONDS:
        return None, "Kein aktueller Detailstand"
    if closed := _live_closed_window(fixture):
        return None, closed
    if not ordinary:
        return None, _live_analysis_gap(fixture)
    teams, source = fixture["teams"], fixture["fixture"]
    phase = source["status"]
    home, away = teams["home"], teams["away"]
    score = score_pair(fixture["goals"])
    native = dict(fixture_id=source["id"], minute=phase["elapsed"], phase=phase["short"],
                  extra=phase.get("extra"), home_id=home["id"], away_id=away["id"],
                  home_goals=score[0], away_goals=score[1])
    clock = ordinary.get("phase_data") or {}
    model_identity = dict(fixture_id=ordinary.get("fixture_id"), minute=ordinary.get("minute"),
                          phase=clock.get("status"), extra=clock.get("extra"),
                          home_id=ordinary.get("home_team_id"), away_id=ordinary.get("away_team_id"),
                          home_goals=ordinary.get("home_score"), away_goals=ordinary.get("away_score"))
    if ("extra" not in clock or not isinstance(ordinary.get("model_version"), str)
            or not ordinary["model_version"].strip()
            or ordinary.get("home_team") != home["name"] or ordinary.get("away_team") != away["name"]
            or any(type(model_identity[k]) is not type(v) or model_identity[k] != v for k, v in native.items())):
        return None, "Live-Stand nicht eindeutig"
    recent_model = ordinary["model_version"] == LIVE_ONLY_MODEL_VERSION
    output_version = ordinary["model_version"]
    if recent_model:
        if phase["short"] == "HT":
            return None, "Halbzeit – kein neuer Live-Trend"
        # Scheduled kickoff identifies the fixture, not the actual whistle.
        # The feed has already verified the recent game clock against receipt times.
        if recent_window is None:
            return None, {
                "collecting": "Live-Verlauf wird gesammelt",
                "missing_stats": "Live-Statistik unvollständig",
            }.get(phase_status, "Live-Daten passen nicht zusammen")
        if anchor_scope(fixture):
            output_version = LIVE_ANCHOR_MODEL_VERSION
            choices = compare_public_anchor(ordinary, recent_window, league=fixture["league"]["id"])
        else:
            output_version = LIVE_PHASE_MODEL_VERSION
            choices = compare_recent_phase_markets(ordinary, recent_window)
        if choices is None:
            return None, "Live-Daten passen nicht zusammen"
    else:
        choices = compare_live_markets(ordinary)
    if choices is None:
        return None, _live_analysis_gap(fixture)
    cards = [(side, minute, extra) for side, minute, extra, off in confirmed_live_dismissals(fixture) if not off]
    if any(sum(c[0] == side for c in cards) != ordinary["red_cards"].get(f"{side}_count")
           for side in ("home", "away")):
        return None, "Platzverweisstand nicht eindeutig"
    if not choices or not choices[0].has_clear_lift:
        return None, "Geprüft – kein Tipp"
    pick = choices[0]
    market_label = display_market(pick.market)

    def num(value, places):
        return f"{value:.{places}f}".replace(".", ",")

    dismissal_note = ""
    if len(cards) == 1:
        side, minute, extra = cards[0]
        when = f"{minute}+{extra}" if extra else str(minute)
        dismissal_note = f", Rot für {teams[side]['name']} ({when}′)"
    if recent_model:
        home_xg, away_xg = recent_window["deltas"]["xg"]
        shot_home, shot_away = recent_window["deltas"]["on_target"]
        reason = (
            f"Letzte {recent_window['minutes']} Spielminuten: Torchancen (xG) "
            f"{num(home_xg, 2)} zu {num(away_xg, 2)}, {shot_home}:{shot_away} Schüsse aufs Tor. "
            f"Bei {score[0]}:{score[1]}{dismissal_note} und gleicher Restzeit steigt die Modellchance "
            f"mit dieser Phase von {live_percent(pick.reference * 100)} auf {live_percent(pick.probability * 100)}."
        )
    else:
        basis = ordinary["xg_data"]
        stats = native_stat_pairs(fixture, native["fixture_id"]) or {}
        on_target = stats.get("on_target", (None, None))
        shots = stats.get("shots", (None, None))
        shot_note = (f" {on_target[0]}:{on_target[1]} Schüsse aufs Tor."
                     if all(type(value) is int for value in (*on_target, *shots))
                     and all(on <= total for on, total in zip(on_target, shots, strict=True)) else "")
        situation = f"{home['name']} – {away['name']}, {score[0]}:{score[1]}{dismissal_note}"
        reason = (f"{situation}. Torchancen (xG): {num(basis['home_xg'], 2)} zu {num(basis['away_xg'], 2)}.{shot_note} "
                  f"Bei gleichem Stand und gleicher Restzeit: {live_percent(pick.reference * 100)} ohne Live-Signale, "
                  f"jetzt {live_percent(pick.probability * 100)}.")
    item = dict(ordinary, model_version=output_version,
                live_comparison={"market": pick.market, "side": pick.side, "label": pick.label,
                                            "market_label": market_label, "reason": reason, "lift": pick.lift})
    candidate = live_football_candidate(item, market=market_label, selection=pick.label,
                                       probability=100 * pick.probability, snapshot_age_seconds=age, freemode=freemode)
    fields = live_snapshot_fields(candidate, item, red=False)
    if not candidate.forecast_available or not fields or any(
            type(fields[k]) is not type(v) or fields[k] != v for k, v in native.items()):
        return None, "Live-Stand nicht eindeutig"
    return (candidate, item, False), "Live-Tipp"
