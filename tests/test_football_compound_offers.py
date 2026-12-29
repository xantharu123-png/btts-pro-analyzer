"""Offline, complete native pages only; no posted bets, requests or price proxies."""

from datetime import timedelta
import sqlite3
from contextlib import closing
import json
from statistics import median

import pytest
import market_consensus as prices
from challenge_engine import CHALLENGE_PREDICTION_VERSION
from tests.test_football_compound_price_binding import with_combo, TOTAL
from tests.test_football_quote_pagination import NOW, START, candidate, page, serve
from tests.test_football_compound_publication import packet
from wettfinder_automation import _compound_quote_options, _publish_football_compounds

HOME = "RESULT_TOTAL_1X_UNDER_4_5"
AWAY = "RESULT_TOTAL_X2_UNDER_4_5"
STATE = "wettfinder_latest.json"
DB = "football_compound_offers.db"


def projection(**changes):
    return packet(
        **(
            dict(
                fixture_id=42,
                home_id=421,
                away_id=422,
                scheduled_start=START,
                model_version=CHALLENGE_PREDICTION_VERSION,
                modeled_at=(NOW - timedelta(minutes=2)).isoformat(),
                probabilities={HOME: 0.81, AWAY: 0.43},
            )
            | changes
        )
    )


def quote(odd="1.25", book=1, value="Home/Draw and Under 4,5", **kwargs):
    return with_combo(TOTAL, value, book=book, odd=odd, **kwargs)


def fetch(monkeypatch, responses, *, at=NOW, model=None):
    samples = prices.CompoundQuotes()
    calls = serve(monkeypatch, responses)
    ordinary = [candidate("BTTS_YES")]
    options = _compound_quote_options(
        [model or projection()], ordinary, samples, now=at
    )
    prices.fetch_football_consensus("offline", ordinary, now=at, **options)
    assert calls == [{"fixture": 42}] + [
        {"fixture": 42, "page": i} for i in range(2, len(responses) + 1)
    ]
    return samples


def rows(folder):
    with closing(
        sqlite3.connect((folder / DB).as_uri() + "?mode=ro", uri=True)
    ) as conn:
        return {
            k: json.loads(v)
            for k, v in conn.execute("SELECT market, books FROM offers")
        }


def test_double_chance_yes_prices_keep_the_exact_side_and_book_in_the_archive(monkeypatch, tmp_path):
    model = projection(probabilities={f"RESULT_BTTS_{s}_YES": 0.4 for s in ("1X", "12", "X2")})
    title = "Double Chance & Both Teams To Score (90 Minutes)"
    sample = with_combo(title, "1X & Yes", odd="3.20")
    sample["bookmakers"][0]["bets"][1]["values"].extend([
        dict(value="12 / Yes", odd="2.245"), dict(value="2X / Yes", odd="1.94"),
        dict(value="1X / No", odd="1.28"),
    ])
    offers = fetch(monkeypatch, {1: page(1, 1, sample)}, model=model)
    _publish_football_compounds(tmp_path / STATE, NOW, [model], offers, now=NOW)
    assert rows(tmp_path) == {
        f"RESULT_BTTS_{side}_YES": [[1, NOW.isoformat(), NOW.isoformat(), odds]]
        for side, odds in [("1X", 3.20), ("12", 2.245), ("X2", 1.94)]
    }


def test_keep_every_book_not_just_the_median_and_only_first_snapshot(
    monkeypatch, tmp_path
):
    from football_compound_publication import FILENAME

    first = fetch(
        monkeypatch,
        {1: page(1, 2, quote("1.14")), 2: page(2, 2, quote("1.46", book=2))},
    )
    state = tmp_path / STATE
    _publish_football_compounds(state, NOW, [projection()], first, now=NOW)
    side = json.loads((tmp_path / FILENAME).read_text(encoding="utf-8"))["games"][0]
    assert side["quotes"][HOME]["odds"] == median([1.14, 1.46])
    assert "bookmaker_id" not in str(side)
    original = rows(tmp_path)
    assert original == {
        HOME: [
            [i, NOW.isoformat(), NOW.isoformat(), odd]
            for i, odd in [(1, 1.14), (2, 1.46)]
        ]
    }
    later = NOW + timedelta(hours=1)
    more = fetch(
        monkeypatch,
        {
            1: page(
                1,
                1,
                quote("1.80", updated=later),
                quote("2.5", book=2, value="Draw/Away & Under 4.5", updated=later),
            )
        },
        at=later,
    )
    _publish_football_compounds(state, NOW, [side], more, now=later)
    saved = rows(tmp_path)
    assert saved[HOME] == original[HOME]
    assert saved[AWAY] == [[2, later.isoformat(), later.isoformat(), 2.5]]


@pytest.mark.parametrize(
    "responses",
    [
        {1: page(1, 2, quote()), 2: page(1, 2, quote())},
        {1: page(1, 1, quote(), quote("1.40"))},
        {1: page(1, 1, quote(extra_value={"suspended": True}))},
        {1: page(1, 1, quote(value="Home & Under 4.5"))},
    ],
)
def test_never_invent_book_receipt_from_unusable_offer(
    tmp_path, monkeypatch, responses
):
    batch = fetch(monkeypatch, responses)
    assert not batch
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    assert not (tmp_path / DB).exists()


def test_plain_median_does_not_create_book_evidence(tmp_path, monkeypatch):
    batch = fetch(monkeypatch, {1: page(1, 1, quote())})
    _publish_football_compounds(
        tmp_path / STATE, NOW, [projection()], dict(batch), now=NOW
    )
    assert not (tmp_path / DB).exists()


def form_pair(**changes):
    from tests.test_football_form_comparison import pair

    return pair(
        **(
            dict(
                fixture_id=42,
                league_id=7,
                home_id=421,
                away_id=422,
                kickoff=START,
                captured_at=(NOW - timedelta(minutes=1)).isoformat(),
                model_version=CHALLENGE_PREDICTION_VERSION,
            )
            | changes
        )
    )


def event(folder, score=(2, 1), **changes):
    from football_form_comparison import append_pairs, settle_pairs

    path = folder / "football_form_comparison.db"
    p = form_pair(**changes)
    assert (
        append_pairs(path, [p], recorded_at=NOW + timedelta(minutes=30))["inserted"]
        == 1
    )
    if score is not None:
        result = dict(
            fixture=dict(id=42, date=START, status={"short": "FT"}),
            league=dict(id=7),
            teams=dict(home=dict(id=p["home_id"]), away=dict(id=p["away_id"])),
            goals=dict(zip(("home", "away"), score)),
        )
        assert (
            settle_pairs(path, result, observed_at=NOW + timedelta(hours=8))["settled"]
            == 1
        )


def review(folder):
    from football_compound_offers import review_under45

    return review_under45(folder, since=NOW - timedelta(hours=1))


@pytest.mark.parametrize(
    "prices_in_order,score,expected",
    [
        (("1.14", "1.46"), (2, 1), {"floor": 1}),
        (("1.25", "1.05"), (2, 1), {"floor": 1}),
        (("1.20", "1.48"), (2, 2), {"fresh": dict(n=1, hits=1, net=0.2)}),
        (("1.22", "1.46"), (3, 2), {"fresh": dict(n=1, hits=0, net=-1)}),
        (("1.26", "1.24"), (1, 2), {"fresh": dict(n=1, hits=0, net=-1)}),
        (("1.26", "1.24"), None, {"open": 1}),
    ],
)
def test_direction_then_first_real_price_not_best(
    tmp_path, monkeypatch, prices_in_order, score, expected
):
    batch = fetch(
        monkeypatch,
        {1: page(1, 1, quote(prices_in_order[1], book=2), quote(prices_in_order[0]))},
    )
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    event(tmp_path, score)
    report = review(tmp_path)
    assert report[HOME] == {"selected": 1, **expected}
    assert not report[AWAY]["selected"]


def test_no_proxy_if_other_side_is_priced_or_teams_changed(tmp_path, monkeypatch):
    batch = fetch(
        monkeypatch,
        {1: page(1, 1, quote(book=1), quote(book=3, value="Draw/Away & Under 4.5"))},
    )
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    event(tmp_path, home_id=422, away_id=421)
    assert review(tmp_path)[HOME] == {"selected": 1, "missing": 1}


def test_pick_only_consistent_favourite_and_use_older_book_separately(
    tmp_path, monkeypatch
):
    event(tmp_path, (0, 0), with_form=(0.1, 0.3, 0.6), without_form=(0.2, 0.3, 0.5))
    batch = fetch(monkeypatch, {1: page(1, 1, quote(book=1))})
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    assert review(tmp_path)[AWAY] == {"selected": 1, "missing": 1}
    later = NOW + timedelta(hours=1)
    more = fetch(
        monkeypatch,
        {1: page(1, 1, quote("1.54", book=9, value="Draw/Away & Under 4.5"))},
        at=later,
    )
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], more, now=later)
    assert review(tmp_path)[AWAY] == {
        "selected": 1,
        "older": dict(n=1, hits=1, net=0.54),
    }


def test_disagreement_and_missing_db_do_not_create_an_offer_file(tmp_path):
    event(tmp_path, without_form=(0.3, 0.3, 0.4))
    assert review(tmp_path) == {HOME: {"selected": 0}, AWAY: {"selected": 0}}
    assert not (tmp_path / DB).exists()


def test_preview_cannot_cover_pair_or_displace_same_day_prices(tmp_path, monkeypatch):
    preview = fetch(monkeypatch, {1: page(1, 1, quote("1.96"))})
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], preview, now=NOW)
    event(tmp_path, captured_at=(NOW + timedelta(minutes=10)).isoformat())
    assert review(tmp_path)[HOME] == {"selected": 1, "missing": 1}
    at = NOW + timedelta(minutes=20)
    same_day = projection(modeled_at=(at - timedelta(minutes=11)).isoformat())
    more = fetch(
        monkeypatch, {1: page(1, 1, quote("1.27", updated=at))}, at=at, model=same_day
    )
    _publish_football_compounds(tmp_path / STATE, NOW, [same_day], more, now=at)
    assert review(tmp_path)[HOME] == {
        "selected": 1,
        "fresh": dict(n=1, hits=1, net=0.27),
    }


def test_ledger_failure_does_not_change_publication(tmp_path, monkeypatch, caplog):
    from football_compound_publication import FILENAME, load_football_compounds

    batch = fetch(monkeypatch, {1: page(1, 1, quote())})
    with closing(sqlite3.connect(tmp_path / DB)) as conn:
        conn.execute("CREATE TABLE unrelated (k INTEGER)")
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    assert "Compound offer evidence failed" in caplog.text
    (record,) = load_football_compounds(tmp_path / FILENAME, NOW, now=NOW).values()
    assert record["quotes"][HOME]["odds"] == 1.25
    with closing(sqlite3.connect(tmp_path / DB)) as conn:
        assert conn.execute("SELECT name FROM sqlite_master").fetchall() == [
            ("unrelated",)
        ]


def test_regular_all_sport_job_freezes_one_native_page_without_new_requests(
    tmp_path, monkeypatch
):
    import wettfinder_automation as job
    import forecast_evidence
    from config_loader import AppConfig
    from football_compound_publication import write_football_compounds, FILENAME

    path = tmp_path / STATE
    model = projection()
    ordinary = candidate("BTTS_YES")
    ordinary.update(
        key=ordinary["candidate_id"],
        model_version=CHALLENGE_PREDICTION_VERSION,
        evidence_stage="RELEASED",
        conservative_probability=0.57,
        probability_haircut=0.05,
        status="MODEL_SELECTION",
        probability=0.62,
        home_team="Team A",
        away_team="Team B",
    )
    job.write_state(
        dict(model_candidates=[ordinary], generated_at=model["modeled_at"]), path
    )
    write_football_compounds(
        tmp_path / FILENAME, model["modeled_at"], [model], {}, now=NOW
    )
    monkeypatch.setattr(job, "STATE_PATH", path)
    monkeypatch.setattr(job, "_require_price_worker_idle", lambda: None)
    monkeypatch.setattr(job, "_record_visible_default_leads", lambda *a, **kw: None)
    monkeypatch.setattr(
        job, "_quotes_run_settlement", lambda *a, **kw: dict(status="skipped")
    )
    monkeypatch.setattr(
        forecast_evidence, "record_current_closing_quotes", lambda *a, **kw: {}
    )
    calls = serve(monkeypatch, {1: page(1, 1, quote("1.31"))})
    for at in (NOW, NOW + timedelta(minutes=3)):
        job.refresh_prices_only(
            state_path=path,
            quote_sport="all",
            now=at,
            config=AppConfig(api_football_key="offline"),
        )
    assert calls == [{"fixture": 42}]
    assert rows(tmp_path) == {HOME: [[1, NOW.isoformat(), NOW.isoformat(), 1.31]]}
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["model_candidates"][0]["probability"] == 0.62


def test_rescheduled_games_never_duplicate_or_reuse_earlier_prices(
    tmp_path, monkeypatch
):
    event(tmp_path)
    batch = fetch(monkeypatch, {1: page(1, 1, quote("1.55"))})
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    event(tmp_path, score=None, kickoff=(NOW + timedelta(hours=8)).isoformat())
    assert review(tmp_path)[HOME] == {"selected": 0}


def test_first_model_choice_excludes_unknown_revision(tmp_path):
    event(tmp_path, model_version="another-version")
    assert review(tmp_path)[HOME] == {"selected": 0}


def scheduled_job(monkeypatch, tmp_path, capsys, *, systemd=True):
    import sys
    import wettfinder_automation as job

    monkeypatch.setattr(job, "STATE_PATH", tmp_path / STATE)
    monkeypatch.setattr(
        sys,
        "argv",
        ["wettfinder_automation.py", "--quotes-only", "--quote-sport", "all"],
    )
    if systemd:
        monkeypatch.setenv("INVOCATION_ID", "test-run")
    else:
        monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.setattr(job, "refresh_prices_only", lambda **_: {"errors": 0})
    monkeypatch.setattr(job, "_scheduled_nhl_reports", lambda *args: None)
    monkeypatch.setattr(job, "_report_disk_headroom", lambda: False)
    assert job.main() == 0
    return json.loads(capsys.readouterr().out)


def test_regular_job_reports_settled_units_without_manual_rerun(
    tmp_path, monkeypatch, capsys
):
    batch = fetch(monkeypatch, {1: page(1, 1, quote("1.34"))})
    _publish_football_compounds(tmp_path / STATE, NOW, [projection()], batch, now=NOW)
    event(tmp_path)
    before = {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}
    summary = scheduled_job(monkeypatch, tmp_path, capsys)["football_compound_review"]
    assert summary["since"] == "2026-12-27T23:00:00+00:00"
    assert summary["by_market"][HOME] == {
        "selected": 1,
        "fresh": dict(n=1, hits=1, net=0.34),
    }
    assert summary["by_market"][AWAY] == {"selected": 0}
    assert before == {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}


def test_manual_job_does_not_run_study_and_missing_pairs_do_not_break_prices(
    tmp_path, monkeypatch, capsys
):
    assert "football_compound_review" not in scheduled_job(
        monkeypatch, tmp_path, capsys, systemd=False
    )
    report = scheduled_job(monkeypatch, tmp_path, capsys)["football_compound_review"]
    assert report == {"status": "unavailable", "error_type": "FileNotFoundError"}
    assert not list(tmp_path.iterdir())
