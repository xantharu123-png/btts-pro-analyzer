"""Deterministic, price-free facts for a short public forecast explanation.

No inference from prose, prices, other candidates or current provider data.
The optional evidence envelope is bound to native event/side identity and the
original model clocks. Legacy rows deliberately receive an honest fallback.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
from typing import Mapping
from zoneinfo import ZoneInfo

from challenge_engine import MARKET_BY_KEY


_SCHEMA = "football-card-analysis-v1"
_CONTEXT_MAX_AGE = timedelta(minutes=75)
_ZURICH = ZoneInfo("Europe/Zurich")
_GOAL_KINDS = {"result", "double_chance", "btts", "total", "total_range", "team_total", "team_range", "result_total", "mixed_or"}
_COUNT_UNITS = {"corner_total": "Ecken", "team_corners": "Ecken", "yellow_total": "Gelbe Karten", "team_yellow": "Gelbe Karten"}
# Operational presentation review windows, not empirical prediction filters.
MODEL_HIGHLIGHT_MAX_AGE = timedelta(minutes=150)
DAILY_MODEL_HIGHLIGHT_MAX_AGE = timedelta(hours=24)
TENNIS_COVERAGE_REVIEW_DAYS = 14


@dataclass(frozen=True)
class ForecastAnalysis:
    basis: str
    caution: str
    samples: str = ""
    supported: bool = False
    data_age: str = ""
    data_current: bool = True


def _mapping(value: object) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _number(value: object) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def _integer(value: object, *, minimum: int = 0) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _clock(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def format_model_clock(value: object) -> str:
    """Readable local time, kept separate from underlying coverage dates."""
    clock = _clock(value)
    return clock.astimezone(_ZURICH).strftime('%d.%m.%Y %H:%M') if clock else 'unbekannt'


def _alias(row: Mapping, first: str, second: str) -> object:
    if first in row and second in row and row[first] != row[second]:
        return None
    return row.get(first, row.get(second))


def _identity(row: Mapping, *, clocks: bool = True) -> dict | None:
    result = {name: row.get(name) for name in (
        "candidate_id", "fixture_id", "home_team", "away_team", "market_key", "probability", "model_scope",
    )}
    result["home_id"] = _alias(row, "home_id", "home_team_id")
    result["away_id"] = _alias(row, "away_id", "away_team_id")
    scheduled = _clock(_alias(row, "scheduled_start", "kickoff"))
    if (
        not all(_integer(result[name], minimum=1) for name in ("fixture_id", "home_id", "away_id"))
        or result["home_id"] == result["away_id"]
        or not all(isinstance(result[name], str) and 0 < len(result[name].strip()) <= 200 for name in (
            "candidate_id", "home_team", "away_team", "market_key", "model_scope",
        ))
        or not _number(result["probability"])
        or not 0 < result["probability"] < 1
        or scheduled is None
    ):
        return None
    result["scheduled_start"] = scheduled.isoformat()
    if clocks:
        for field in ("modeled_at", "input_cutoff_at"):
            value = row.get(field)
            clock = _clock(value)
            if value is not None and clock is None:
                return None
            if clock is not None and clock > scheduled:
                return None
            result[field] = clock.isoformat() if clock else None
        if result["modeled_at"] and result["input_cutoff_at"] and result["input_cutoff_at"] > result["modeled_at"]:
            return None
    return result


DOUBLE_CHANCE_EXCLUDED_RESULT = {'DC_1X': 2, 'DC_X2': 0, 'DC_12': 1}


def validated_double_chance_probabilities(market_key, probability, vector):
    """Exactly one shared regulation-time distribution, agreeing with the saved marginal."""
    excluded = DOUBLE_CHANCE_EXCLUDED_RESULT.get(market_key) if isinstance(market_key, str) else None
    if (excluded is None or not isinstance(vector, (list, tuple)) or len(vector) != 3
            or not all(type(p) in (int, float) and 0 <= p <= 1 for p in vector)
            or type(probability) not in (int, float) or not 0 < probability < 1
            or not math.isclose(math.fsum(vector), 1., rel_tol=0., abs_tol=1e-10)
            # ChallengeCandidate stores the marginal rounded to six decimals.
            or not math.isclose(1. - vector[excluded], probability, rel_tol=0., abs_tol=5.001e-7)):
        return None
    return tuple(float(p) for p in vector)


def _football_model_pin(row):
    values = [row[key] for key in ('model_version', 'prediction_version') if row.get(key) is not None]
    if (not values or not all(isinstance(v, str) and 0 < len(v) <= 200 and v == v.strip() for v in values)
            or any(v != values[0] for v in values)):
        return None
    return values[0]


def _basis_projection(raw: Mapping, *, identity=None, model_pin=None) -> dict:
    result = {}
    for home, away in (("expected_home_goals", "expected_away_goals"), ("expected_market_home", "expected_market_away")):
        if all(_number(raw.get(field)) for field in (home, away)):
            result.update({home: raw[home], away: raw[away]})
    if raw.get("expected_unit") in ("Ecken", "Gelbe Karten"):
        result["expected_unit"] = raw["expected_unit"]
    for field in ("venue_samples", "national_samples", "form_samples"):
        values = raw.get(field)
        if isinstance(values, (tuple, list)) and len(values) == 2 and all(_integer(n, minimum=1) for n in values):
            result[field] = list(values)
    if identity is not None:
        if (model_pin is not None and identity['modeled_at'] is not None and identity['input_cutoff_at'] is not None
                and raw.get('result_probabilities_version') == model_pin):
            vector = validated_double_chance_probabilities(identity['market_key'], identity['probability'],
                                                          raw.get('result_probabilities'))
            if vector is not None:
                result['result_probabilities'] = list(vector)
                result['result_probabilities_version'] = model_pin
        from daily3_comparison import validated_comparison
        comparison = validated_comparison(raw.get('market_comparison'), identity=identity)
        if comparison is not None:
            result['market_comparison'] = comparison
        from football_customer_facts import validated_football_recent_results
        recent = validated_football_recent_results(raw.get('customer_recent_results'), identity=identity)
        if recent is not None:
            result['customer_recent_results'] = recent
    return result


def _player_names(value: object) -> list[str] | None:
    """Optional bounded plain names; no provider prose, IDs or markup trust."""
    if not isinstance(value, (list, tuple)) or len(value) > 100:
        return None
    if any(not isinstance(name, str) or not 0 < len(name.strip()) <= 120
           or any(ord(char) < 32 for char in name) for name in value):
        return None
    return list(dict.fromkeys(name.strip() for name in value if not name.strip().isdigit()))


def _context_projection(raw: Mapping, *, include_names: bool = True) -> dict:
    """Keep typed observation facts and optional names, never provider prose."""
    result = {}
    for axis, statuses in (
        ("h2h", ("passed", "neutral", "blocked", "unavailable")),
        ("weather", ("passed", "observed", "blocked", "unavailable")),
    ):
        check = _mapping(raw.get(axis))
        if ((axis == "h2h" and "matches" in check and not _integer(check["matches"]))
                or (axis == "weather" and "veto_applied" in check
                    and not isinstance(check["veto_applied"], bool))):
            continue
        if (
            check.get("status") in statuses
            and check.get("availability") in ("available", "provider_unavailable", "invalid")
            and _clock(check.get("checked_at")) is not None
        ):
            result[axis] = {field: check[field] for field in ("status", "availability", "checked_at")}
            if axis == "h2h" and _integer(check.get("matches")):
                result[axis]["matches"] = check["matches"]
            if axis == "weather" and isinstance(check.get("veto_applied"), bool):
                result[axis]["veto_applied"] = check["veto_applied"]
    injuries = _mapping(raw.get("injuries"))
    if injuries.get("availability") == "not_covered" or injuries.get("coverage_available") is False:
        result["injuries"] = {"availability": "not_covered", "coverage_available": False,
                              "status": "unavailable"}
    if (
        injuries.get("status") in ("observed", "passed", "blocked")
        and injuries.get("availability") == "available"
        and injuries.get("coverage_available") is True
        and _clock(injuries.get("checked_at")) is not None
        and all(_integer(injuries.get(field)) for field in ("home_missing", "away_missing"))
    ):
        result["injuries"] = {name: injuries[name] for name in (
            "status", "availability", "coverage_available", "checked_at", "home_missing", "away_missing",
        )}
        if isinstance(injuries.get("impact_assessment_complete"), bool):
            result["injuries"]["impact_assessment_complete"] = injuries["impact_assessment_complete"]
        for side in ("home", "away"):
            if _integer(injuries.get(side + "_questionable")):
                result["injuries"][side + "_questionable"] = injuries[side + "_questionable"]
            for suffix in ("_names", "_missing_names", "_questionable_names"):
                if not include_names:
                    continue
                names = _player_names(injuries.get(side + suffix))
                if names is not None:
                    result["injuries"][side + suffix] = names
    # Do not erase malformed or negative records into an innocent gap.
    provider_gap = (injuries.get("availability") == "provider_unavailable"
                    and injuries.get("status") == "unavailable")
    uncovered = result.get("injuries", {}).get("availability") == "not_covered"
    has_players = any(injuries.get(side + field) for side in ("home", "away")
                      for field in ("_missing", "_questionable", "_names", "_missing_names", "_questionable_names"))
    if (injuries.get("veto_applied") is True or injuries.get("material_vetoes")
            or injuries.get("status") == "blocked"
            or (raw.get("injuries") not in (None, {}) and "injuries" not in result and not provider_gap)
            or ((provider_gap or uncovered) and has_players)
            or (uncovered
                and (injuries.get("status") not in (None, "unavailable")
                     or injuries.get("availability") not in (None, "not_covered")
                     or injuries.get("coverage_available") not in (None, False)))):
        result["conflicting"] = True
    lineups = _mapping(raw.get("lineups"))
    if lineups.get("status") == "blocked":
        # Preserve an explicit negative even when its clock is unavailable.
        # This cannot certify a positive check or manufacture a timestamp.
        result["lineups"] = {"status": "blocked"}
        if _clock(lineups.get("checked_at")) is not None:
            result["lineups"]["checked_at"] = lineups["checked_at"]
    elif lineups.get("status") in ("passed", "pending", "confirmation_due", "unavailable") and _clock(lineups.get("checked_at")):
        result["lineups"] = {name: lineups[name] for name in ("status", "checked_at")}
    applied = _mapping(raw.get("probability_integration")).get("applied")
    if isinstance(applied, bool):
        result["probability_integration"] = {"applied": applied}
    if "stale" in raw and raw.get("stale") is not False:
        result["stale"] = True
    if "conflicting" in raw and raw.get("conflicting") is not False:
        result["conflicting"] = True
    return result


def project_football_analysis(row: Mapping, *, model_basis: Mapping) -> dict | None:
    """Attach known candidate facts during the ordinary in-process projection."""
    identity = _identity(row)
    if identity is None or _identity(row, clocks=False) != _identity(model_basis, clocks=False):
        return None
    pin = _football_model_pin(row)
    if pin != _football_model_pin(model_basis) or _identity(model_basis) != identity:
        pin = None
    if pin is not None and 'result_probabilities' in model_basis:
        model_basis = {'result_probabilities_version': pin, **model_basis}
    return {
        "schema": _SCHEMA,
        "identity": identity,
        "basis": _basis_projection(model_basis, identity=identity, model_pin=pin),
        # Names already live in the saved context; do not duplicate those lists
        # in every persisted market's analysis envelope.
        "context": _context_projection(_mapping(row.get("context")), include_names=False),
    }


def read_football_analysis(row: Mapping, *, now: datetime | None = None) -> dict | None:
    """Validate this row only; runtime consumers supply their shared clock.

    Without ``now`` this is structural validation for persisted projection
    checks, not approval to display evidence at any particular time. Never
    acquire a per-row wall clock or rewrite the original source timestamps.
    """
    evidence = _mapping(row.get("analysis_evidence"))
    if evidence.get("schema") != _SCHEMA:
        return None
    identity = _identity(row)
    raw_identity = _mapping(evidence.get("identity"))
    # Dict equality alone treats True as integer 1. Validate both sides before
    # comparison so malformed envelope values cannot impersonate native IDs.
    if identity is None or _identity(raw_identity) != identity or raw_identity != identity:
        return None
    if now is not None:
        if now.tzinfo is None:
            raise ValueError("analysis clock must be timezone-aware")
        current = now.astimezone(timezone.utc)
        for field in ("input_cutoff_at", "modeled_at"):
            source_clock = _clock(identity[field])
            if source_clock is not None and source_clock > current:
                return None
    recorded_context = _mapping(evidence.get("context"))
    context = _context_projection(recorded_context)
    raw_context = _mapping(row.get("context"))
    raw_checks = _context_projection(raw_context)
    # Old envelopes omitted these check facts. Recover only the SAME exact-
    # bound artifact's typed records, never current provider data or a new clock.
    for axis in ("h2h", "weather", "injuries", "lineups"):
        if axis not in raw_context:
            continue
        incoming = _mapping(raw_checks.get(axis))
        recorded = _mapping(context.get(axis))
        if axis not in recorded_context:
            if incoming:
                context[axis] = dict(incoming)
            continue
        # Present contradictory/malformed records cannot be repaired by choosing
        # the favorable version. Optional display names are not check identity.
        fields = ("status", "availability", "coverage_available", "checked_at",
                  "home_missing", "away_missing", "home_questionable", "away_questionable",
                  "impact_assessment_complete", "matches", "veto_applied")
        if not recorded or not incoming or any(
            (_clock(recorded[field]) != _clock(incoming[field]) if field == "checked_at"
             else recorded[field] != incoming[field])
            for field in fields if field in recorded and field in incoming
        ):
            context["conflicting"] = True
        else:
            for field in fields:
                if field not in recorded and field in incoming:
                    context[axis][field] = incoming[field]
    if raw_checks.get("stale") is True:
        context["stale"] = True
    if raw_checks.get("conflicting") is True:
        context["conflicting"] = True
    # Old saved analysis envelopes omitted names. Recover only optional display
    # fields from the SAME artifact row and the SAME typed observation. Never
    # fetch current data or combine another timestamp/team count with this card.
    raw_injuries = _mapping(_context_projection(_mapping(row.get("context"))).get("injuries"))
    recorded_injuries = _mapping(context.get("injuries"))
    # Legacy analysis envelopes omitted unavailable coverage entirely. Only
    # recover this negative fact from the same immutable candidate artifact;
    # never import a fresh list or manufacture zero counts.
    if not recorded_injuries and raw_injuries.get("availability") == "not_covered":
        context["injuries"] = raw_injuries
    binding = ("status", "availability", "coverage_available", "checked_at", "home_missing", "away_missing")
    if (recorded_injuries and all(raw_injuries.get(k) == recorded_injuries.get(k) for k in binding)
            and all(k not in recorded_injuries or raw_injuries.get(k) == recorded_injuries[k]
                    for k in ('home_questionable', 'away_questionable'))):
        for side in ("home", "away"):
            for suffix in ("_names", "_missing_names", "_questionable_names", "_questionable"):
                field = side + suffix
                if field not in recorded_injuries and field in raw_injuries:
                    context["injuries"][field] = raw_injuries[field]
    if "context_stale" in row and row.get("context_stale") is not False:
        context["stale"] = True
    return {
        "schema": _SCHEMA, "identity": identity,
        "basis": _basis_projection(_mapping(evidence.get("basis")), identity=identity,
                                   model_pin=_football_model_pin(row)), "context": context,
    }


def _decimal(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def _percent(value: float) -> str:
    rounded = f"{value * 100:.1f}"
    if rounded == "100.0" and value < 1:
        return ">99,9 %"
    if rounded == "0.0" and value > 0:
        return "<0,1 %"
    return f"{rounded} %".replace(".", ",")


def _limit(number: int, unit: str, side: str, suffix: str) -> str:
    noun = "Tor" if unit == "Tore" and number == 1 else unit
    return f"{'mindestens' if side == 'over' else 'höchstens'} {number} {noun} {suffix}"


def _contract(spec, home: str, away: str) -> tuple[str, str]:
    fixed = {
        "RESULT_HOME": ("Heimsieg", "Remis oder Auswärtssieg"),
        "RESULT_AWAY": ("Auswärtssieg", "Heimsieg oder Remis"),
        "RESULT_DRAW": ("Remis", "Heim- oder Auswärtssieg"),
        "DC_1X": ("Heimsieg oder Remis", "Auswärtssieg"),
        "DC_X2": ("Remis oder Auswärtssieg", "Heimsieg"),
        "DC_12": ("Heim- oder Auswärtssieg", "Remis"),
        "BTTS_YES": ("beide Teams treffen", "mindestens ein Team ohne Tor"),
        "BTTS_NO": ("mindestens ein Team ohne Tor", "beide Teams treffen"),
    }
    if spec.key in fixed:
        return fixed[spec.key]
    if spec.kind in {"total", "team_total", *_COUNT_UNITS}:
        direction = spec.side.split("_")[-1]
        is_team = spec.kind in {"team_total", "team_corners", "team_yellow"}
        suffix = f"für {home if spec.side.startswith('home') else away}" if is_team else "insgesamt"
        unit = _COUNT_UNITS.get(spec.kind, "Tore")
        below = math.floor(spec.threshold)
        over = _limit(below + 1, unit, "over", suffix)
        under = _limit(below, unit, "under", suffix)
        return (over, under) if direction == "over" else (under, over)
    if spec.kind == "team_range":
        team = home if spec.side == "home" else away
        return f"{spec.low}–{spec.high} Tore für {team}", f"Tore für {team} außerhalb dieses Bereichs"
    if spec.kind == "total_range":
        return (f"{spec.low}–{spec.high} Tore insgesamt",
                f"höchstens {spec.low - 1} Tore oder mindestens {spec.high + 1} Tore insgesamt")
    compound = {
        "RESULT_TOTAL_1X_UNDER_3_5": ("DC_1X", "ODER"),
        "RESULT_TOTAL_X2_UNDER_3_5": ("DC_X2", "ODER"),
        "RESULT_TOTAL_12_OVER_1_5": ("DC_12", "ODER"),
        "MIXED_BTTS_OR_OVER_2_5": ("BTTS_YES", "UND"),
        "MIXED_HOME_OR_OVER_2_5": ("RESULT_HOME", "UND"),
        "MIXED_AWAY_OR_OVER_2_5": ("RESULT_AWAY", "UND"),
    }
    if spec.key in compound:
        alias, connective = compound[spec.key]
        result_counter = fixed[alias][1]
        direction = spec.side.rsplit("_", 1)[-1]
        below = math.floor(spec.threshold)
        goal_counter = _limit(below if direction == "over" else below + 1,
                              "Tore", "under" if direction == "over" else "over", "insgesamt")
        # De Morgan: NOT(A AND B) = NOT A OR NOT B, and conversely.
        # Parentheses bind an inner result OR before the outer mixed-market AND.
        if connective == "UND" and " oder " in result_counter:
            result_counter = f"({result_counter})"
        return f"{spec.market}: {spec.selection}", f"{result_counter} {connective} {goal_counter}"
    # These are fixed canonical contracts, never raw provider text. Keep
    # conjunction/disjunction intact instead of inventing one-sided reasoning.
    return f"{spec.market}: {spec.selection}", "Auswahl tritt nicht ein"


def _rate_copy(spec, basis: Mapping, home: str, away: str) -> str | None:
    if spec.kind in _GOAL_KINDS:
        left, right = basis.get("expected_home_goals"), basis.get("expected_away_goals")
        unit = "Tore"
    elif basis.get("expected_unit") == _COUNT_UNITS.get(spec.kind):
        left, right = basis.get("expected_market_home"), basis.get("expected_market_away")
        unit = _COUNT_UNITS.get(spec.kind)
    else:
        return None
    if not _number(left) or not _number(right) or unit is None:
        return None
    if spec.kind == "result" and spec.side in {"home", "away"}:
        value, other, team, opponent = (left, right, home, away) if spec.side == "home" else (right, left, away, home)
        if value == other:
            return f"Die Torprognose ist gleich: {_decimal(value)} Tore für beide Teams"
        direction = "höher" if value > other else "niedriger"
        scenario = "Außenseiter-Szenario: " if value < other else ""
        return f"{scenario}Die Torprognose liegt für {team} {direction}: {_decimal(value)} Tore gegenüber {_decimal(other)} für {opponent}"
    if spec.kind in {"team_total", "team_range", "team_corners", "team_yellow"}:
        value, team = (left, home) if spec.side.startswith("home") else (right, away)
        return f"Das Modell erwartet {_decimal(value)} {unit} für {team}"
    pair = f"{_decimal(left)} für {home}, {_decimal(right)} für {away}"
    if spec.kind in {"total", "total_range", "corner_total", "yellow_total", "result_total", "mixed_or"}:
        if not _number(left + right):
            return None
        return f"Das Modell erwartet {_decimal(left + right)} {unit} insgesamt ({pair})"
    return f"Das Modell erwartet {_decimal(left)} {unit} für {home} und {_decimal(right)} für {away}"


def _sample_copy(basis: Mapping) -> str:
    venue, national, form = (
        basis.get("venue_samples"), basis.get("national_samples"), basis.get("form_samples")
    )
    parts = []
    if national:
        parts.append(f"{national[0]} / {national[1]} A-Länderspiele")
    elif venue:
        parts.append(f"{venue[0]} Heimspiele / {venue[1]} Auswärtsspiele")
    if form:
        parts.append(
            f"je {form[0]} letzte Spiele beider Teams"
            if form[0] == form[1]
            else f"letzte Spiele: {form[0]} des Heimteams / {form[1]} des Auswärtsteams"
        )
    return f"Basis: {'; Form: '.join(parts)}" if parts else ""


def _context_caution(context: Mapping, now: datetime) -> str:
    def fresh(axis):
        clock = _clock(axis.get("checked_at"))
        return clock is not None and context.get("stale") is not True and timedelta(0) <= now - clock <= _CONTEXT_MAX_AGE

    injuries = _mapping(context.get("injuries"))
    lineups = _mapping(context.get("lineups"))
    if injuries.get("availability") == "not_covered":
        text = "Verletzungsdaten für dieses Spiel nicht abgedeckt"
    elif fresh(injuries):
        clock = _clock(injuries["checked_at"]).astimezone(_ZURICH)
        text = f"Kaderstand {clock.strftime('%d.%m. %H:%M')}: {injuries['home_missing']}/{injuries['away_missing']} Ausfälle gemeldet (Heim/Auswärts)"
        if fresh(lineups) and lineups.get("status") in {"pending", "confirmation_due"}:
            text += ", Aufstellungen noch offen"
            lineup_clock = _clock(lineups["checked_at"]).astimezone(_ZURICH)
            if lineup_clock != clock:
                text += f" (Stand {lineup_clock.strftime('%d.%m. %H:%M')})"
        elif not fresh(lineups):
            text += ", Aufstellungen nicht aktuell belegt"
        if _mapping(context.get("probability_integration")).get("applied") is False:
            text += "; ihre Wirkung ist in dieser Wahrscheinlichkeit nicht eingerechnet"
        elif injuries.get("impact_assessment_complete") is False:
            text += "; ihre Wirkung ist nicht vollständig belegt"
    else:
        text = "Unsicherheit: aktueller Kaderstand nicht belegt"
    return text + "."


def _tennis_inputs(signal):
    context = _mapping(signal.context_evidence)
    inputs, players = _mapping(context.get('model_inputs')), _mapping(context.get('players'))
    clock = _clock(signal.modeled_at)
    if (clock is None or _clock(context.get('observed_at')) != clock
            or not all(name and _mapping(players.get(side)).get('player') == name
                       for side, name in (('a', signal.competitor_a), ('b', signal.competitor_b)))
            or signal.competitor_a == signal.competitor_b
            or signal.selected_competitor not in (signal.competitor_a, signal.competitor_b)):
        return {}
    return inputs


def _tennis_data_age(inputs, now):
    kinds = {'result_date': 'Ergebnisse bis', 'tournament_start_proxy': 'Erfasste Turniere bis'}
    kind = kinds.get(inputs.get('stats_through_kind'))
    try:
        through = date.fromisoformat(inputs.get('stats_through'))
    except (TypeError, ValueError):
        through = None
    current = bool(through and kind and 0 <= (now.date()-through).days <= TENNIS_COVERAGE_REVIEW_DAYS)
    text = f'{kind} {through:%d.%m.%Y}' if through and kind else 'Datenstand unbekannt'
    model_clock = _clock(inputs.get('model_built_at'))
    cutoff = _clock(inputs.get('training_cutoff'))
    for field, clock in (('model_built_at', model_clock), ('training_cutoff', cutoff)):
        # An explicitly malformed/future provenance clock is not current proof.
        if inputs.get(field) is not None and (clock is None or clock > now):
            current = False
    if cutoff and through and through > cutoff.date():
        current = False
    return text, current


def _sport_analysis(signal, sport, now):
    """Exact-bound public facts, shared by normal cards and Daily3."""
    from team_sport_forecasts import SOURCE, valid_research_row, research_signal_row
    if signal.source == SOURCE and valid_research_row(research_signal_row(signal), now=now):
        basis = signal.team_sport_snapshot['team_sport_forecast']
        from team_customer_facts import team_customer_explanation, team_display_names
        facts = team_customer_explanation(signal)
        shown = signal.selected_competitor
        if sport == 'basketball' and shown in (signal.competitor_a, signal.competitor_b):
            a, b = team_display_names(signal)
            shown = a if shown == signal.competitor_a else b
        selection = shown if signal.selection == signal.selected_competitor else signal.selection
        return ForecastAnalysis(
            (' '.join(facts['reasons']) if sport in {'eishockey', 'ice_hockey'} and facts['reasons'] else
             (f'{shown} ist die Außenseiter-Auswahl. ' if signal.probability < .5 else '')+f'Bewertung für {shown}: '+(' '.join(facts['reasons']) or f'Das sportspezifische Modell bewertet {selection} mit {_percent(signal.probability)}. {signal.market}.')),
            (facts['counterpoint'] or '')+' Modell noch nicht unabhängig bestätigt. Verletzungen und Müdigkeit sind nicht als numerische Effekte angewendet.',
            f"Basis: {basis['training_games']} abgeschlossene Spiele; Heimteam {basis['home_games']}, Auswärtsteam {basis['away_games']}. Zeitlich getrennte Auswertung: {basis['evaluation']['count']} Spiele.",
            supported=True)
    if sport == 'tennis':
        inputs = _tennis_inputs(signal)
        age, current = _tennis_data_age(inputs, now)
        surfaces = {'hard': 'Hartplatz', 'clay': 'Sand', 'grass': 'Rasen', 'carpet': 'Teppich'}
        surface = surfaces.get(str(inputs.get('surface', '')).casefold())
        if inputs.get('surface_in_model') is True and surface:
            from tennis.customer_facts import format_customer_records
            from tennis.surface_evidence import format_surface_evidence, tennis_choice_reason
            surface_evidence = _mapping(_mapping(signal.context_evidence).get('surface_evidence'))
            surface_text = format_surface_evidence(
                surface_evidence, signal.competitor_a, signal.competitor_b
            )
            records = format_customer_records(signal.context_evidence,
                signal.competitor_a, signal.competitor_b, modeled_at=signal.modeled_at)
            reason, counter = tennis_choice_reason(signal.context_evidence,
                signal.competitor_a, signal.competitor_b, signal.selected_competitor,
                signal.probability, modeled_at=signal.modeled_at, market_key=signal.market_key)
            basis = ' '.join(part for part in (reason, *records) if part)
            if not records:
                fallback = (surface_text + '. Sieg-/Niederlagenbilanz nicht verfügbar.'
                    if surface_text and surface_evidence.get('surface') == inputs.get('surface')
                    else f'Gespielt wird auf {surface}. Eine aktuelle Spielbilanz liegt nicht vor.')
                basis = ' '.join(part for part in (reason, fallback) if part)
            return ForecastAnalysis(
                basis, counter,
                supported=True, data_age=age, data_current=current)
    if sport in {'e-sport', 'esports'}:
        evidence = _mapping(signal.context_evidence)
        clock = _clock(signal.modeled_at)
        if (evidence.get('schema') != 'esports-card-basis-v1' or clock is None
                or not signal.provider_event_id or evidence.get('provider_event_id') != signal.provider_event_id
                or _clock(evidence.get('modeled_at')) != clock
                or not signal.competitor_a or not signal.competitor_b
                or signal.competitor_a == signal.competitor_b
                or evidence.get('competitor_a') != signal.competitor_a
                or evidence.get('competitor_b') != signal.competitor_b):
            return None
        left, right = evidence.get('elo_a'), evidence.get('elo_b')
        if (not all(_number(n) and 0 < n < 10000 for n in (left, right))
                or signal.selected_competitor not in (signal.competitor_a, signal.competitor_b)):
            return None
        from team_customer_facts import team_customer_explanation
        facts = team_customer_explanation(signal)
        return ForecastAnalysis(
            ' '.join(facts['reasons']) or f'{signal.selected_competitor} ist die Außenseiter-Auswahl in diesem Spielstärkenvergleich.',
            facts['counterpoint'] or '',
            samples=' '.join(facts['recent']),
            supported=True)
    return None


def football_context_highlight_reason(context, *, now, max_age=_CONTEXT_MAX_AGE, uncovered_injuries_ok=False):
    """Qualify typed original football checks, not lineup completeness or prose.

    Only daily picks may treat unavailable injuries as unknown. Contradictory
    data, actual vetoes and all other checks still exclude the row.
    """
    if _mapping(_mapping(context).get('lineups')).get('status') == 'blocked':
        return 'Spielinformationen sprechen gegen die Auswahl'
    context = _context_projection(_mapping(context), include_names=False)
    # The stale flag marks a context older than the 75-minute TOP window. A daily
    # automatic selection (max_age of a day, owner 05.11.2026) judges each check's own
    # clock against that lifetime instead; a conflicting check always vetoes.
    stale_veto = context.get('stale') is True and max_age <= _CONTEXT_MAX_AGE
    if stale_veto or context.get('conflicting') is True:
        return 'Spielinformationen nicht aktuell belegt'
    for axis, statuses in (
        ('h2h', ('passed', 'neutral')),
        ('weather', ('passed', 'observed')),
        ('injuries', ('passed', 'observed')),
    ):
        check = _mapping(context.get(axis))
        if (axis == 'injuries' and uncovered_injuries_ok
                and (not check or check.get('availability') == 'not_covered')):
            continue
        checked = _clock(check.get('checked_at'))
        if (check.get('status') not in statuses or check.get('availability') != 'available'
                or checked is None or not timedelta(0) <= now-checked <= max_age
                or check.get('veto_applied') is True):
            return 'Spielinformationen nicht aktuell belegt'
    return ''


def forecast_highlight_reason(signal, *, now, analysis=None, check_context=True, match_day=None,
                              admit_research_sports=frozenset()):
    """Empty qualifies presentation; model-only qualification preserves direction.

    ``match_day`` names the Zurich day whose daily automatic rows keep the daily
    model lifetime; by default the current day. Only the read-only Doublebet
    preview of the listed next day passes tomorrow (owner 11.11.2026).

    ``admit_research_sports`` names team-sport research models a caller admits
    without independent confirmation. Only Doublebet passes ice hockey (owner
    11.11.2026); such a row keeps the daily model lifetime of its match day.
    """
    sport = str(signal.sport or '').strip().casefold().replace('ß', 'ss')
    research = getattr(signal, 'source', None) == 'team_sport_research'
    if research and sport not in admit_research_sports:
        return 'Modell noch nicht unabhängig bestätigt'
    clock = _clock(signal.modeled_at)
    if clock is None:
        return 'Modellzeit unbekannt'
    max_age = MODEL_HIGHLIGHT_MAX_AGE
    if research or getattr(signal, 'source', None) == 'automated_wettfinder_forecast':
        start = _clock(getattr(signal, 'scheduled_start', None))
        day = now.astimezone(_ZURICH).date() if match_day is None else match_day
        if start is not None and start > now and start.astimezone(_ZURICH).date() == day:
            max_age = DAILY_MODEL_HIGHLIGHT_MAX_AGE
    if not timedelta(0) <= now-clock <= max_age:
        return 'Modellstand nicht aktuell belegt'
    analysis = analysis or build_forecast_analysis(signal, now=now)
    if not analysis.supported:
        return 'Keine exakt zugeordneten Modellgrundlagen'
    if not analysis.data_current:
        return 'Datenstand nicht aktuell belegt'
    # Context is a downstream TOP admission check, not model evidence/ranking.
    # Shared direction selection retains every model-only gate above.
    if not check_context:
        return ''
    if sport in {'fussball', 'football'}:
        evidence = read_football_analysis(vars(signal), now=now)
        context = _mapping(evidence.get('context')) if evidence else {}
        # A pending morning lineup is not evidence against the model. Only an
        # explicit adverse check excludes highlighting; no blanket release gate.
        return football_context_highlight_reason(context, now=now)
    return ''


def build_forecast_analysis(signal, *, now: datetime | None = None) -> ForecastAnalysis:
    """Compose at most four factual sentences; HTML escaping belongs to UI."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("analysis clock must be timezone-aware")
    current = current.astimezone(timezone.utc)
    sport = str(signal.sport or "").strip().casefold().replace("ß", "ss")
    sport_analysis = _sport_analysis(signal, sport, current)
    if sport_analysis:
        return sport_analysis
    football = sport in {"fussball", "football"}
    spec = MARKET_BY_KEY.get(signal.market_key) if football else None
    home, away = signal.home_team or "Heimteam", signal.away_team or "Auswärtsteam"
    contract, counter = _contract(spec, home, away) if spec else (
        f"{signal.market or 'Auswahl'}: {signal.selection or signal.label}", "Auswahl tritt nicht ein",
    )
    evidence = read_football_analysis(vars(signal), now=current) if football else None
    basis = _mapping(evidence.get("basis")) if evidence else {}
    rates = _rate_copy(spec, basis, home, away) if spec else None
    if rates:
        explanation = f"{rates}; für „{contract}“ setzt das Modell {_percent(signal.probability)} an."
    else:
        explanation = f"Das gespeicherte Modell bewertet {contract} mit {_percent(signal.probability)}; konkrete Modellgrundlagen fehlen in diesem Datenstand."
    caution = f"Gegenrisiko – {counter}: {_percent(1 - signal.probability)}"
    if football and signal.model_scope in ("cross_competition_provisional_forecast", "cross_competition_unvalidated"):
        caution += "; die unterschiedliche Stärke ihrer Ligen ist noch nicht zuverlässig berücksichtigt"
    caution += "."
    if football:
        caution += " " + _context_caution(_mapping(evidence.get("context")) if evidence else {}, current)
    age, data_current = _tennis_data_age(_tennis_inputs(signal), current) if sport == 'tennis' else ('', True)
    samples = _sample_copy(basis) if rates else ""
    if football and rates:
        from football_customer_facts import football_customer_analysis
        customer = football_customer_analysis(signal, now=current)
        if customer:
            explanation = customer.summary
            caution = customer.counterargument + ' ' + _context_caution(
                _mapping(evidence.get('context')) if evidence else {}, current)
            if signal.model_scope in ('cross_competition_provisional_forecast', 'cross_competition_unvalidated'):
                caution += ' Die unterschiedliche Stärke ihrer Ligen ist noch nicht zuverlässig berücksichtigt.'
    return ForecastAnalysis(explanation, caution, samples, bool(rates and samples), age, data_current)
