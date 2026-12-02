"""Quote-independent historical calibration checks for frozen public Tageskombis."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from math import fsum, sqrt
from types import MappingProxyType


POLICY = "daily-accumulator-reliability-v1"
MIN_GAMES = 25
MIN_TEST_DAYS = 20
MIN_BASELINE_DECIDED = 20
MIN_GAIN_PP = 5
_Z_95 = 1.959963984540054
_DECIDED = frozenset({"WIN", "LOSS"})
_OUTCOMES = _DECIDED | {"VOID", "UNRESOLVED"}
_SIZES = (3, 4, 5, 6)


@dataclass(frozen=True, slots=True)
class ReliabilityCell:
    games: int
    wins: int
    conflicts: int
    mean_probability: float | None
    wilson_upper: float | None
    verdict: bool | None
    reason: str


@dataclass(frozen=True, slots=True)
class ReliabilityFit:
    through_day: date
    cells: Mapping
    events: frozenset


def _day(value):
    value = date.fromisoformat(value) if isinstance(value, str) else value
    if type(value) is not date:
        raise ValueError("expected a Zurich calendar day")
    return value


def _label(value):
    if not isinstance(value, str) or not 0 < len(value) <= 256 or value.strip() != value:
        raise ValueError("invalid reliability identity")
    return value


def _cell_key(row):
    p = row["probability"]
    if type(p) not in (float, int) or not 0 < p < 1:
        raise ValueError("invalid model probability")
    return (_label(row["sport"]), _label(row["market_key"]), _label(row["model_version"]), min(9, int(p * 10)))


def _wilson_upper(wins, total):
    if not total or wins == total:
        return 1.0 if total else None
    p, z2 = wins / total, _Z_95 ** 2
    return (p + z2/(2*total) + _Z_95*sqrt((p*(1-p) + z2/(4*total))/total)) / (1+z2/total)


def _cell(games, wins, mean, conflicts):
    upper = _wilson_upper(wins, games)
    if conflicts:
        verdict, reason = False, "conflicting_event_observations"
    elif games < MIN_GAMES:
        verdict, reason = None, "insufficient_distinct_games"
    elif upper < mean:
        verdict, reason = False, "overconfident"
    else:
        verdict, reason = True, "not_clearly_overconfident"
    return ReliabilityCell(games, wins, conflicts, mean, upper, verdict, reason)


def fit_reliability(rows, *, through_day):
    """Use only outcomes already known by the cutoff; the archive caller verifies that clock."""
    end, cells, events = _day(through_day), defaultdict(dict), set()
    for row in rows:
        day = _day(row["day"])
        if day > end:
            raise ValueError("training row is after the cutoff")
        outcome = row["outcome"]
        if outcome not in _DECIDED:
            raise ValueError("training row must be terminal WIN or LOSS")
        key = _cell_key(row)
        event = _label(row["event_key"])
        events.add((key[0], event))
        observations = cells[key]
        item = (day, row["probability"], outcome)
        if event in observations and observations[event] != item:
            observations[event] = None  # a later duplicate cannot undo an identity conflict
        else:
            observations[event] = item
    fitted = {}
    for key, observations in cells.items():
        clean = [entry for entry in observations.values() if entry is not None]
        n = len(clean)
        fitted[key] = _cell(n, sum(outcome == "WIN" for _, _, outcome in clean),
                            fsum(p for _, p, _ in clean)/n if n else None, len(observations)-n)
    return ReliabilityFit(end, MappingProxyType(fitted), frozenset(events))


def reliability_verdict(fit, leg):
    """True = sufficient history, not clearly overconfident; None = insufficient."""
    try:
        cell = fit.cells.get(_cell_key(leg))
    except (KeyError, TypeError, ValueError):
        return None
    return cell.verdict if cell is not None else None


def fit_payload(fit):
    """Small JSON projection; derived verdicts are never accepted from storage."""
    cells = [dict(sport=sport, market_key=market, model_version=version, band=band,
                  games=cell.games, wins=cell.wins, conflicts=cell.conflicts, mean_probability=cell.mean_probability)
             for (sport, market, version, band), cell in sorted(fit.cells.items())]
    return dict(policy=POLICY, through_day=fit.through_day.isoformat(),
                events=[list(event) for event in sorted(fit.events)], cells=cells)


def fit_from_payload(payload):
    """Restore a bounded immutable fit and recompute verdicts from validated counts."""
    if (not isinstance(payload, dict) or set(payload) != {"policy", "through_day", "events", "cells"}
            or payload["policy"] != POLICY or not isinstance(payload["through_day"], str)
            or not isinstance(payload["events"], list) or len(payload["events"]) > 100_000
            or not isinstance(payload["cells"], list) or len(payload["cells"]) > 30_000):
        raise ValueError("invalid reliability artifact")
    end = _day(payload["through_day"])
    events = set()
    for pair in payload["events"]:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("invalid fit event identity")
        key = _label(pair[0]), _label(pair[1])
        if key in events:
            raise ValueError("duplicate fit event")
        events.add(key)
    event_counts = Counter(sport for sport, _ in events)
    labels = ("sport", "market_key", "model_version")
    number_fields = ("games", "wins", "conflicts")
    expected = {*labels, *number_fields, "band", "mean_probability"}
    cells = {}
    for item in payload["cells"]:
        if not isinstance(item, dict) or set(item) != expected:
            raise ValueError("invalid reliability cell")
        sport, market, version = (_label(item[key]) for key in labels)
        band, mean = item["band"], item["mean_probability"]
        games, wins, conflicts = (item[key] for key in number_fields)
        if (type(band) is not int or not 0 <= band < 10
                or any(type(n) is not int or n < 0 for n in (games, conflicts, wins))
                or not 0 < games+conflicts <= event_counts[sport] or wins > games
                or (games == 0 and mean is not None)
                or (games > 0 and (type(mean) not in (float, int) or not band/10 <= mean <= (band+1)/10))):
            raise ValueError("invalid reliability cell counts or probability band")
        key = sport, market, version, band
        if key in cells:
            raise ValueError("duplicate reliability cell")
        cells[key] = _cell(games, wins, mean, conflicts)
    if {key[0] for key in cells} != set(event_counts):
        raise ValueError("fit event/cell coverage differs")
    return ReliabilityFit(end, MappingProxyType(cells), frozenset(events))


def _summary(records):
    counts = Counter(status for _, _, status in records)
    decided = sum(counts[k] for k in ("all_correct", "exactly_one_loss", "multiple_losses"))
    return dict(slips=len(records), available_days=len({day for day, _, _ in records}),
                decided_days=len({day for day, _, status in records if status != "incomplete_or_void"}),
                decided=decided, all_correct=counts["all_correct"], exactly_one_loss=counts["exactly_one_loss"],
                multiple_losses=counts["multiple_losses"], incomplete_or_void=counts["incomplete_or_void"],
                complete_hit_rate=counts["all_correct"]/decided if decided else None)


def holdout_failure_reasons(before, after):
    """Recompute approval from the result counts, including on artifact load."""
    fields = ("slips", "available_days", "decided_days", "decided", "all_correct")
    for summary in (before, after):
        if (any(type(summary[k]) is not int or summary[k] < 0 for k in fields)
                or not summary["decided_days"] <= min(summary["available_days"], summary["decided"])
                or not max(summary["available_days"], summary["decided"]) <= summary["slips"]
                or summary["all_correct"] > summary["decided"]):
            raise ValueError("inconsistent holdout counts")
    if any(after[k] > before[k] for k in fields):
        raise ValueError("filtered holdout cannot add slips, days or winners")
    bn, an, bw, aw = (before["decided"], after["decided"], before["all_correct"], after["all_correct"])
    bdays, adays = before["available_days"], after["available_days"]
    reasons = []
    if before["decided_days"] < MIN_TEST_DAYS:
        reasons.append("insufficient_test_days")
    if bn < MIN_BASELINE_DECIDED:
        reasons.append("insufficient_decided_baseline_tickets")
    if not bdays or 2*adays < bdays:
        reasons.append("insufficient_day_retention")
    if not bn or not an or 100*(aw*bn-bw*an) < MIN_GAIN_PP*bn*an:
        reasons.append("insufficient_complete_hit_rate_gain")
    if aw < bw:
        reasons.append("fewer_all_correct_tickets")
    return reasons


def compare_reliability_holdout(fit, slips, *, from_day, through_day):
    """Filter exact original slips; never simulate a replacement or re-rank an observed day."""
    first, last = _day(from_day), _day(through_day)
    if first <= fit.through_day:
        raise ValueError("holdout overlaps training days")
    if not 0 <= (last-first).days < 366:
        raise ValueError("invalid holdout period")
    baseline, filtered, receipts, event_days, exclusions = [], [], set(), {}, Counter()
    for slip in slips:
        day, size, legs = _day(slip["day"]), slip["size"], slip["legs"]
        if not first <= day <= last or type(size) is not int or size not in _SIZES or len(legs) != size:
            raise ValueError("invalid or out-of-window original slip")
        receipt = day, size
        if receipt in receipts:
            raise ValueError("duplicate original slip for the same day/size")
        receipts.add(receipt)
        outcomes, flags, events = [], set(), set()
        for leg in legs:
            sport, _, _, _ = _cell_key(leg)
            event = sport, _label(leg["event_key"])
            if event in fit.events:
                raise ValueError("holdout overlaps a training event")
            if event in events or event_days.setdefault(event, day) != day or _day(leg.get("day", day)) != day:
                raise ValueError("duplicate or conflicting holdout event day")
            events.add(event)
            outcome = leg["outcome"]
            if outcome not in _OUTCOMES:
                raise ValueError("invalid slip leg outcome")
            outcomes.append(outcome)
            verdict = reliability_verdict(fit, leg)
            if verdict is not True:
                flags.add("blocked_legs" if verdict is False else "unknown_legs")
        misses = outcomes.count("LOSS")
        status = ("incomplete_or_void" if any(o not in _DECIDED for o in outcomes) else
                  ("all_correct", "exactly_one_loss", "multiple_losses")[min(misses, 2)])
        record = day, size, status
        baseline.append(record)
        if not flags:
            filtered.append(record)
        else:
            exclusions.update(flags)
    before, after = _summary(baseline), _summary(filtered)
    bn, an, bw, aw = (before["decided"], after["decided"], before["all_correct"], after["all_correct"])
    bdays, adays = before["available_days"], after["available_days"]
    gain = 100*(aw/an-bw/bn) if bn and an else None
    reasons = holdout_failure_reasons(before, after)
    return dict(policy=POLICY, training_through_day=fit.through_day.isoformat(), from_day=first.isoformat(),
                through_day=last.isoformat(), window_days=(last-first).days+1,
                activation_eligible=not reasons, reasons=reasons, baseline=before, filtered=after,
                day_retention=adays/bdays if bdays else None, complete_hit_rate_gain_pp=gain,
                excluded_slips_by_reason=dict(sorted(exclusions.items())),
                by_size={size: dict(baseline=_summary([r for r in baseline if r[1] == size]),
                                    filtered=_summary([r for r in filtered if r[1] == size])) for size in _SIZES})
