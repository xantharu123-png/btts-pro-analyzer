from datetime import date, datetime, timedelta, timezone
import pytest
from scripts import market_followup as report


def row(key, outcome, event=1, **updates):
    fields = dict(event_key=f"football:{event}", sport="football", market_key=key,
                  selection="12" if key == "DC_12" else "Unter 1.5",
                  publication_id="original", forecast_id=f"{event}-{key}",
                  modeled_at="pre", input_cutoff_at="earlier", model_version="m", policy_version="p",
                  status=outcome, probability=.73, quote_status="stale")
    return dict(fields, **updates)


def test_compare_only_matching_revision_and_coexisting_inventory():
    lead = row("RESULT_HOME", "LOSS", publication_id="page")
    entry = dict(lead, publication_id="original")
    choice = row("DC_12", "WIN")
    same = row("DC_12", "WIN", event=2)
    cases = [entry, choice, same, row("DC_12", "UNRESOLVED", event=3)]
    result = report.football_comparison([lead, same], cases)["DC_12"]
    assert result["primary"]["wins"] == 1
    assert result["available"]["wins"] == 2
    assert result["available"]["other"] == 1
    assert result["alternative_only"] == 1
    assert result["paired"] == 1 and result["primary_only"] == 0
    for change in (dict(modeled_at="new"), dict(input_cutoff_at="later"), dict(policy_version="other"),
                   dict(status="VOID"), dict(model_version="second"), dict(forecast_id="different")):
        assert report.football_comparison([dict(lead, **change)], cases)["DC_12"]["paired"] == 0
    assert report.football_comparison([lead], [entry, dict(choice, publication_id="other")])["DC_12"]["paired"] == 0


def test_duplicate_receipts_are_not_hits():
    choice = row("AWAY_UNDER_1_5", "WIN")
    with pytest.raises(ValueError, match="duplicate"):
        report.football_comparison([], [choice, choice])


def test_aggregate_prices_by_number_of_bets_not_by_window():
    def period(size, wins, net):
        values = {"provider": {"priced": size, "won": wins, "profit": net},
                  "retrieval_only": {"priced": 0, "won": 0, "profit": None}}
        return dict(status="ok", opening_reasons={"fresh": size}, opening_by_clock=values, later_by_clock=values)

    a = report.price_summary([period(4, 4, 1.5), period(1, 0, -1.)])
    assert a["opening_reasons"] == {"fresh": 5}
    assert a["opening_by_clock"]["provider"]["roi"] == pytest.approx(.1)
    assert a["later_by_clock"]["provider"]["won"] == 4
    assert a["later_by_clock"]["retrieval_only"]["roi"] is None
    assert report.price_summary([period(4, 4, 1.5), {"status": "unavailable"}]) == {"status": "unavailable"}

def test_periods_and_offered_vs_shown_are_separate():
    first = date(2026, 11, 28)
    last = first + timedelta(days=29)
    days = [a + timedelta(days=d) for a, b in report.windows(first, last)
            for d in range((b-a).days + 1)]
    assert days == [first + timedelta(days=k) for k in range(30)]
    with pytest.raises(ValueError):
        report.review(None, first, last, datetime(2026, 12, 27, tzinfo=timezone.utc))
    rows = [dict(event_id=i, result=status, rendered=shown, market=["winner", side, None])
            for i, (status, shown, side) in enumerate([("win", False, "away"), ("loss", True, "home"),
                                                       ("open", True, "home")])]
    item = report.volleyball_summary(rows)["winner"]
    assert item["offered"] == {"wins": 1, "decided": 2, "other": 1}
    assert item["shown"] == {"wins": 0, "decided": 1, "other": 1}
