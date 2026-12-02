"""Causal public-slip audit and opt-in quality policy; never reads odds as inputs."""

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

SCHEMA = "public-combo-reliability-v1"
APPROVED_FILE = "daily_combo_reliability_approved.json"
ZURICH = ZoneInfo("Europe/Zurich")
SURFACE = "wettfinder_default_inventory"


def _day(value):
    return value if type(value) is date else date.fromisoformat(value)


def build_reliability_review(history_db, forecast_db, combos_db, *, train_from, test_from, test_through, as_of=None):
    """Fit on known earlier public selections; test the existing published slips only."""
    from consumer_tip_performance import build_consumer_tip_performance_report
    from daily_accumulator_performance import build_public_combo_performance
    from daily_accumulator_reliability import compare_reliability_holdout, fit_payload, fit_reliability

    train_from, test_from, test_through = map(_day, (train_from, test_from, test_through))
    now = as_of or datetime.now(timezone.utc)
    if (now.utcoffset() is None
            or not train_from < test_from <= test_through < now.astimezone(ZURICH).date()
            or (test_through - train_from).days > 90):
        raise ValueError("need disjoint completed Zurich periods (at most 91 days)")
    training_cutoff = datetime.combine(test_from, time.min, ZURICH)
    train_end = test_from - timedelta(days=1)
    archived = build_consumer_tip_performance_report(history_db, forecast_db, from_day=train_from,
        through_day=train_end, as_of=training_cutoff, surface=SURFACE)
    training = [row for row in archived["selections"]
                if row["causal"] and not row["invalid_result_evidence"] and row["outcome"] in {"WIN", "LOSS"}]
    fit = fit_reliability(training, through_day=train_end)
    slips, day = [], test_from
    while day <= test_through:
        data = build_public_combo_performance(combos_db, forecast_db, day=day, as_of=now)
        slips.extend(dict(slip, day=day.isoformat()) for slip in data["slips"])
        day += timedelta(days=1)
    check = compare_reliability_holdout(fit, slips, from_day=test_from, through_day=test_through)
    return dict(schema_version=SCHEMA, issued_at=now.isoformat(), train_from=train_from.isoformat(),
                known_before=training_cutoff.isoformat(), training_rows=len(training),
                fit=fit_payload(fit), holdout=check)


def fit_for_publication(artifact, *, as_of):
    """Accept only the dated output of a successful, earlier held-out review."""
    from daily_accumulator_reliability import POLICY, fit_from_payload, holdout_failure_reasons

    try:
        if as_of.utcoffset() is None or artifact["schema_version"] != SCHEMA:
            return None
        issued = datetime.fromisoformat(artifact["issued_at"])
        check = artifact["holdout"]
        fit = fit_from_payload(artifact["fit"])
        first, last = _day(check["from_day"]), _day(check["through_day"])
        if (fit is None or issued.utcoffset() is None or not issued <= as_of <= issued+timedelta(days=30)
                or check.get("activation_eligible") is not True or check.get("reasons") != []
                or check["policy"] != POLICY or _day(check["training_through_day"]) != fit.through_day
                or fit.through_day != first-timedelta(days=1)
                or datetime.fromisoformat(artifact["known_before"]) != datetime.combine(first, time.min, ZURICH)
                or not first <= last < issued.astimezone(ZURICH).date() <= as_of.astimezone(ZURICH).date()
                or not 0 < check["baseline"]["available_days"] <= (last-first).days+1
                or holdout_failure_reasons(check["baseline"], check["filtered"])):
            return None
        return fit
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None
