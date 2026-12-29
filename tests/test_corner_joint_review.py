from datetime import datetime, timedelta, timezone
import pytest

import corner_joint_review as study

NOW = datetime(2026, 12, 29, 8, tzinfo=timezone.utc)
START = NOW + timedelta(hours=2)
AFTER = START + timedelta(hours=2)
G = "GOALS_HOME_OVER_9_5"
C = "CORNERS_AWAY_UNDER_10_5"


def model():
    ps = {k: 0.15 for k in study.KEYS}
    ps.update({G: 0.25, C: 0.3})
    return dict(
        fixture=7,
        home=2,
        away=3,
        league=39,
        kickoff=START.isoformat(),
        version="test-v1",
        modeled=NOW.isoformat(),
        probabilities=ps,
    )


def batch(*offers, minute=10, age=2):
    at = NOW + timedelta(minutes=minute)
    return dict(
        fixture=7,
        home=2,
        away=3,
        kickoff=START.isoformat(),
        fetched=at.isoformat(),
        candidates=["Match Result & Total Corners"],
        books=[
            (book, key, (at - timedelta(minutes=age)).isoformat(), at.isoformat(), odd)
            for book, key, odd in offers
        ],
    )


def ft(home=4, away=6):
    return dict(
        fixture=dict(id=7, date=START.isoformat(), status=dict(short="FT")),
        league=dict(id=39),
        teams=dict(home=dict(id=2), away=dict(id=3)),
        goals=dict(home=1, away=0),
        statistics=[
            dict(team=dict(id=i), statistics=[dict(type="Corner Kicks", value=v)])
            for i, v in [(3, away), (2, home)]
        ],
    )


def test_report_freezes_first_before_prices_and_settles_only_real_pair(tmp_path):
    study.save(
        tmp_path,
        [model()],
        [batch((6, C, 2.2), (3, G, 2.6))],
        now=NOW + timedelta(minutes=11),
    )
    study.save(
        tmp_path,
        [model()],
        [batch((6, C, 8.8), minute=31)],
        now=NOW + timedelta(minutes=31),
    )
    assert study.review(tmp_path, now=NOW + timedelta(minutes=35))["settled"] == 0
    study.settle(tmp_path, ft(), None, observed_at=AFTER)
    study.settle(tmp_path, ft(), None, observed_at=AFTER)
    report = study.review(tmp_path, now=AFTER)
    assert report["modeled"] == report["settled"] == 1
    assert report["markets"][G]["fresh"]["net"] == 1.6
    assert report["markets"][C]["fresh"]["net"] == 1.2
    assert report["leaders"]["GOALS"]["fresh"]["n"] == 1
    assert report["leaders"]["CORNERS"]["fresh"]["n"] == 1
    assert study.review(tmp_path, now=START)["settled"] == 0
    study.settle(tmp_path, ft(6, 4), None, observed_at=AFTER)
    assert study.review(tmp_path, now=AFTER)["settled"] == 0


def test_prices_never_reorder_or_backfill(tmp_path):
    other = "GOALS_AWAY_OVER_9_5"
    study.save(tmp_path, [], [batch((1, G, 4.0))], now=NOW + timedelta(minutes=11))
    study.save(
        tmp_path,
        [model()],
        [batch((2, other, 3.0), minute=21)],
        now=NOW + timedelta(minutes=22),
    )
    study.settle(tmp_path, ft(), None, observed_at=AFTER)
    r = study.review(tmp_path, now=AFTER)
    assert r["leaders"]["GOALS"]["unpriced"] == 1
    assert r["markets"][other]["fresh"]["net"] == -1.0
    assert r["markets"][G]["unpriced"] == 1


@pytest.mark.parametrize(
    "changes",
    [
        dict(home=3, away=2),
        dict(fixture=3),
        dict(kickoff=(START + timedelta(hours=1)).isoformat()),
    ],
)
def test_price_identity_required(tmp_path, changes):
    study.save(
        tmp_path,
        [model()],
        [batch((1, G, 4.0)) | changes],
        now=NOW + timedelta(minutes=11),
    )
    assert study.review(tmp_path, now=AFTER)["markets"][G]["unpriced"] == 1


def test_floor_old_prices_and_pregame_required(tmp_path):
    third = "GOALS_HOME_UNDER_10_5"
    study.save(
        tmp_path,
        [model()],
        [batch((1, G, 1.19), (2, C, 3.0), age=60), batch((1, third, 2.0), minute=-5)],
        now=NOW + timedelta(minutes=11),
    )
    study.settle(tmp_path, ft(), None, observed_at=AFTER)
    r = study.review(tmp_path, now=AFTER)
    assert r["markets"][C]["older"]["n"] == 1
    assert r["markets"][G]["below_floor"] == 1
    assert r["markets"][third]["unpriced"] == 1


def test_no_fake_wins_or_missing_stats_as_zero(tmp_path):
    study.save(tmp_path, [model()], [], now=NOW)
    game = ft(5, 5)
    stats = game.pop("statistics")
    study.settle(tmp_path, game, None, observed_at=AFTER)
    study.settle(
        tmp_path,
        game | {"teams": dict(home=dict(id=3), away=dict(id=2))},
        stats,
        observed_at=AFTER,
    )
    assert study.review(tmp_path, now=AFTER)["settled"] == 0
    study.settle(tmp_path, game, stats, observed_at=AFTER)
    r = study.review(tmp_path, now=AFTER)
    assert r["settled"] == 1
    assert r["markets"][C]["wins"] == 0
    assert r["markets"][G]["wins"] == 1
    assert r["markets"]["GOALS_HOME_UNDER_10_5"]["wins"] == 1


def test_scheduled_price_capture_does_not_need_an_existing_compound(
    tmp_path, monkeypatch
):
    from tests.test_special_football_prices import publish, fixture, page, NOW as AT

    quotes = publish(tmp_path, monkeypatch, {1: page(1, 1, fixture())})
    assert study.review(tmp_path, now=AT)["checked"] == 1
    assert not quotes.corner_batches


def test_archive_report_and_title_diagnostic(tmp_path):
    import json

    study.save(tmp_path, [model()], [batch()], now=NOW + timedelta(minutes=12))
    report = study.write_review(tmp_path, now=START)
    assert report["checked"] == 1 and report["priced_fixtures"] == 0
    assert report["observed_titles"] == {"Match Result & Total Corners": 1}
    assert (
        json.loads((tmp_path / "corner_joint_review.json").read_text())["profile"][
            "fixtures"
        ]
        == 0
    )


def test_build_captures_research_before_price_and_never_changes_ui(monkeypatch):
    import challenge_engine as engine
    import corner_joint_model
    from tests.test_football_supplemental_market_math import _match

    match, history = _match()
    opts = dict(
        candidate_profile=engine.CANDIDATE_PROFILE_WETTFINDER,
        goal_model=engine.PRODUCTION_GOAL_MODEL,
    )
    baseline = engine.build_fixture_candidates(match, history, {}, **opts)
    packets = []
    monkeypatch.setattr(
        corner_joint_model, "predict", lambda f, h, as_of: model()["probabilities"]
    )
    actual = engine.build_fixture_candidates(
        match, history, {}, corner_joint_capture=packets.append, **opts
    )
    assert actual == baseline and actual
    assert len(packets) == 1 and packets[0]["fixture"] == 9001
    assert packets[0]["probabilities"] == model()["probabilities"]


def test_actual_settlement_hook_uses_only_existing_receipts(tmp_path, monkeypatch):
    from tests import test_forecast_evidence_settlement as old

    db = tmp_path / "forecast_evidence.db"
    old.record(db, monkeypatch, [old.football_row(market="CORNERS_OVER_7_5")])

    class Provider(old.FootballProvider):
        def details_by_fixture(self, ids):
            items = super().details_by_fixture(ids)
            items[1]["league"] = {"id": 39}
            return items

    provider = Provider()
    m = model() | dict(
        fixture=1,
        home=10,
        away=20,
        kickoff=old.START.isoformat(),
        modeled=old.DECISION.isoformat(),
    )
    study.save(tmp_path, [m], [], now=old.DECISION)
    old.run(
        db, football_provider=provider, form_comparison_path=tmp_path / "comparison.db"
    )
    assert provider.calls == [("details", (1,)), ("statistics", 1)]
    assert study.review(tmp_path, now=old.NOW)["settled"] == 1


def test_full_pages_both_contracts_without_ordinary_compound_targets(
    tmp_path, monkeypatch
):
    import market_consensus as mc
    import wettfinder_automation as wf
    from tests.test_football_quote_pagination import (
        serve,
        candidate,
        NOW as at,
        START as kickoff,
        page,
    )
    from tests.test_special_football_prices import bet, fixture

    g = bet("Match Result & Total Corners (90 Minutes)", **{"Home & Over 9.5": "2.50"})
    c = bet(
        "Most Corners & Total Corners (90 Minutes)", **{"Away & Under 10.5": "3.50"}
    )
    calls = serve(monkeypatch, {1: page(1, 1, fixture(g, c))})
    quotes = mc.CompoundQuotes()
    quotes.corner_models.append(
        model()
        | dict(fixture=42, home=421, away=422, kickoff=kickoff, modeled=at.isoformat())
    )
    rows = [candidate("BTTS_YES")]
    mc.fetch_football_consensus(
        "offline", rows, now=at, **wf._compound_quote_options([], rows, quotes, now=at)
    )
    assert calls == [{"fixture": 42}]
    wf._publish_special_football_prices(
        tmp_path / "wettfinder_latest.json", quotes, now=at
    )
    r = study.review(tmp_path, now=at)
    assert r["priced_fixtures"] == 1 and all(
        r["markets"][k]["unpriced"] == 0 for k in (G, C)
    )
