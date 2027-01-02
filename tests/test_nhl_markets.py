"""NHL markets: model before offer, strict scope and prospective settlement."""

from copy import deepcopy
from datetime import timedelta
import math

import pytest
from scipy.stats import poisson, skellam

import nhl_markets as nhl
from team_sport_forecasts import team_sport_forecast_rows
from test_nhl_overnight_window import NOW, OVERNIGHT, TARGET, daily_batch


@pytest.fixture
def rows(monkeypatch):
    batch = daily_batch(monkeypatch, [OVERNIGHT])[0]
    return team_sport_forecast_rows(batch, now=NOW, target_date=TARGET)


def _dog_history(tmp_path, *, away=True, close=4, count=5):
    from scanners.completed_history import CompletedHistoryStore

    clock = NOW - timedelta(hours=1)
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db", clock=lambda: clock)
    past = []
    for i in range(count):
        # Newest first. Include a shootout loss and swap home ice on alternate days.
        d, f = (2, 3) if i < close else (1, 4)
        h, a = (f, d) if away else (d, f)
        row = final("SO" if i == 0 else "REG", h, a)
        game = str(2026020090 - i)
        row.update(event_id=game, provider_event_id=game, game_type=2, season="20262027",
                   start_time=(NOW - timedelta(days=i+1)).isoformat())
        if i % 2:
            for attr in ("team", "team_id", "score"):
                k, v = "home_" + attr, "away_" + attr
                row[k], row[v] = row[v], row[k]
            row["winner_side"] = "away" if h > a else "home"
        past.append(row)
    store.record("NHL", "history", past)
    return past


@pytest.mark.parametrize("home_win", [.55, .45, .60, .40, .50, .72])
def test_nhl_profile_has_strict_boundaries_and_correct_team(tmp_path, rows, home_win):
    from dataclasses import replace
    import nhl_market_review as study

    m = replace(nhl.models(rows, NOW)[0], home_win=home_win, home_goals=3.1, away_goals=2.8)
    _dog_history(tmp_path, away=home_win > .5)
    form = study.underdog_forms(tmp_path, [m]).get(m)
    keys = {line.key for line in m.markets() if study.profile_line(m, line, form)}
    if home_win == .55:
        assert keys == {"handicap:-1.5", "away:1.5", "away:2.5"}
    elif home_win == .45:
        assert keys == {"handicap:+1.5", "home:1.5", "home:2.5"}
    else:
        assert not keys


def test_profile_does_not_flip_under_to_over_for_a_close_game(rows):
    from dataclasses import replace
    from nhl_market_review import profile_line

    m = replace(nhl.models(rows, NOW)[0], home_win=.55, home_goals=3.1, away_goals=2.2)
    lines = {line.key: line for line in m.markets()}
    assert profile_line(m, lines["away:1.5"], 4)
    assert not lines["away:2.5"].positive
    assert not profile_line(m, lines["away:2.5"], 4)
    assert not profile_line(m, lines["home:2.5"], 5)


def test_nhl_profile_only_past_five_both_teams_and_latest_known_revision(tmp_path, rows):
    from dataclasses import replace
    from scanners.completed_history import CompletedHistoryStore
    import nhl_market_review as study

    m = replace(nhl.models(rows, NOW)[0], home_win=.55)
    assert not study.underdog_forms(tmp_path, [m])
    past = _dog_history(tmp_path, close=3, count=6)
    later = replace(m, modeled=NOW+timedelta(minutes=2))
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db",
                                  clock=lambda: NOW+timedelta(minutes=1))
    store.record("NHL", "correction", [dict(past[4], home_score=3, away_score=2)])
    assert study.underdog_forms(tmp_path, [later, m]) == {m: 3, later: 4}
    last = replace(m, modeled=NOW+timedelta(minutes=4))
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db",
                                  clock=lambda: NOW+timedelta(minutes=3))
    store.record("NHL", "changed", [dict(r, home_team_id="98", home_team="NEW")
                                     for r in (past[0], past[2])])
    assert last not in study.underdog_forms(tmp_path, [last])


@pytest.mark.parametrize("bad", [
    {"season": "20252026"}, {"last_period_type": "OT"}, {"game_type": 3},
    {"status": "retracted", "retraction_reason": "score withdrawn"}, {"home_team_id": "8"},
])
def test_nhl_profile_needs_five_valid_distinct_games(tmp_path, rows, bad):
    from dataclasses import replace
    from scanners.completed_history import CompletedHistoryStore
    import nhl_market_review as study

    m = replace(nhl.models(rows, NOW)[0], home_win=.55)
    past = _dog_history(tmp_path)
    assert study.underdog_forms(tmp_path, [m]) == {m: 4}
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db",
                                  clock=lambda: NOW-timedelta(minutes=5))
    store.record("NHL", "update", [dict(past[-1], **bad)])
    assert not study.underdog_forms(tmp_path, [m])


@pytest.mark.price_policy("floor")
def test_nhl_profile_is_visible_once_and_respects_single_market_floor(tmp_path, rows, monkeypatch):
    from dataclasses import replace
    from ev_signal_sources import ModelSignal
    import ev_signal_sources
    import test_handball_wettfinder_ui as viewer
    import nhl_market_review as study

    m = replace(nhl.models(rows, NOW)[0], home_win=.55, home_goals=3.1, away_goals=2.8)
    monkeypatch.setattr(nhl, "models", lambda *args: (m,))
    monkeypatch.setattr(ev_signal_sources, "AUTOMATED_WETTFINDER_PATH", tmp_path / "daily.json")
    signals = [ModelSignal(event_label=row["event"],
               **{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__}) for row in rows]
    before = viewer._render(monkeypatch, (), normal=signals, instant=NOW)
    assert 'data-nhl-profile' not in before.html
    _dog_history(tmp_path)
    page = viewer._render(monkeypatch, (), normal=signals, instant=NOW)
    marked = [(html, ctx) for html, _, ctx in page.ui.markdown_calls if 'data-nhl-profile' in html]
    assert len(marked) == 3
    assert page.receipts == before.receipts and page.bookmarks == before.bookmarks
    assert any('2,80 erwartete Tore' in html and 'Über 1,5' in html for html, _ in marked)
    assert sum('Canadiens: Über 2,5 Tore' in html and '60 Min.' in html for html, _ in marked) == 1
    for html, context in marked:
        assert 'Außenseiterprofil' in html and '4 von 5' in html and 'Canadiens' in html
        assert 'data-confidence' not in html and 'data-event-lead' not in html
        assert not any(k == 'expander' for k, _ in context)
    assert page.html.count('Über 1,5 Tore') == before.html.count('Über 1,5 Tore')
    assert page.html.count('Über 2,5 Tore') == before.html.count('Über 2,5 Tore')
    assert page.html.count('data-key="nhl:') == before.html.count('data-key="nhl:')
    study.capture(tmp_path, [m], NOW)
    books = panel()
    books[0]["bets"].append(dict(id=11, name="Total - Away", values=[
        dict(value="Over 1.5", odd="1.19"), dict(value="Under 1.5", odd="3.00")]))
    assert study.observe(tmp_path, m, 52, books, NOW)
    after = viewer._render(monkeypatch, (), normal=signals, instant=NOW)
    assert after.html.count('data-nhl-profile') == 2
    assert 'Canadiens: Über 1,5 Tore' not in after.html
    assert 'Canadiens: Über 2,5 Tore' in after.html
    assert 'Canadiens +1,5' in after.html
    books[0]["bets"][1]["values"][0]["odd"] = "1.19"
    books[0]["bets"][-1]["values"][0]["odd"] = "1.20"
    later = NOW + timedelta(minutes=1)
    assert study.observe(tmp_path, m, 52, books, later)
    latest = viewer._render(monkeypatch, (), normal=signals, instant=later)
    assert latest.html.count('data-nhl-profile') == 2
    assert 'Canadiens: Über 1,5 Tore' in latest.html
    assert 'Canadiens: Über 2,5 Tore' not in latest.html


@pytest.mark.parametrize("count,close,bucket", [(5, 4, "matched"), (5, 5, "matched"),
                                               (5, 3, "other"), (4, 4, "unknown")])
def test_nhl_profile_paired_return_uses_frozen_profile_and_first_book(tmp_path, rows, count, close, bucket):
    from dataclasses import replace
    from scanners.completed_history import CompletedHistoryStore
    import nhl_market_review as study

    t = NOW.replace(month=12, day=28, hour=10)
    m = replace(nhl.models(rows, NOW)[0], home_win=.55, home_goals=3.1, away_goals=2.8,
                modeled=t, start=t+timedelta(hours=5))
    _dog_history(tmp_path, close=close, count=count)
    study.capture(tmp_path, [m], t)
    books = panel()
    books[0]["bets"].append(dict(id=11, name="Total - Away", values=[
        dict(value="Over 1.5", odd="1.19"), dict(value="Under 1.5", odd="3.00")]))
    assert study.observe(tmp_path, m, 52, books, t)
    books[0]["bets"][-1]["values"][0]["odd"] = "1.50"
    assert study.observe(tmp_path, m, 52, books, t+timedelta(hours=1))
    end = m.start + timedelta(hours=4)
    assert not study.report(tmp_path, t)["underdog_profile"]["matched"]
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db", clock=lambda: end)
    store.record("NHL", "result", [dict(final("REG", 2, 4), start_time=m.start.isoformat())])
    prof = study.report(tmp_path, end)["underdog_profile"]
    line = prof[bucket]["other:+1.5"]
    assert line["paired"] == line["hits"] == 1 and line["winner_hits"] == 0
    assert line["roi_paired"] == .70 and line["winner_roi_paired"] == -1
    assert prof[bucket]["other:over:1.5"]["paired"] == 0
    assert not any(g for k, g in prof.items() if k != bucket)


@pytest.mark.parametrize("case", [
    "both", "home_dog", "below_floor", "different_books", "later_packet",
    "under", "no_form", "outside_profile", "before_start", "no_price",
])
def test_profile_team_totals_followup_same_game_and_pre_match_offer(tmp_path, rows, case):
    from dataclasses import replace
    from scanners.completed_history import CompletedHistoryStore
    import nhl_market_review as study

    t = NOW.replace(year=2027, month=1, day=1, hour=12, minute=0)
    home = case == "home_dog"
    m = replace(nhl.models(rows, NOW)[0], home_win=.45 if home else .55,
                home_goals=3.1, away_goals=2.2 if case == "under" else 2.8,
                modeled=t, start=t+timedelta(hours=3 if case == "before_start" else 4))
    if case != "no_form":
        _dog_history(tmp_path, away=not home, close=3 if case == "outside_profile" else 4)
    assert study.capture(tmp_path, [m], t) == 1
    # No winner quote: team goals must stand on their own.
    high = panel()[0]["bets"][0 if home else 1]
    low = dict(id=high["id"], name=high["name"], values=[
        dict(value="Over 1.5", odd="1.19" if case == "below_floor" else "1.20"),
        dict(value="Under 1.5", odd="3.00")])
    books = [dict(id=8, name="A", bets=[low, high])]
    if case in ("different_books", "later_packet"):
        books = [dict(id=8, name="A", bets=[low]), dict(id=3, name="B", bets=[high])]
    if case == "later_packet":
        assert study.observe(tmp_path, m, 52, books[:1], t)
        books = [dict(id=8, name="A", bets=[low, high])]
    if case != "no_price":
        assert study.observe(tmp_path, m, 52, books, t+timedelta(minutes=5))

    end = m.start + timedelta(hours=4)
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db", clock=lambda: end)
    score = final("OT", 3, 2) if home else final("SO", 2, 3)
    store.record("NHL", "result", [dict(score, start_time=m.start.isoformat())])
    assert not study.report(tmp_path, end-timedelta(seconds=1))["underdog_totals"]["lines"]
    review = study.report(tmp_path, end)
    lines = review["underdog_totals"]["lines"]
    if case in ("no_form", "outside_profile", "before_start"):
        assert not lines
        return
    one = lines["other:over:1.5"]
    assert one["n"] == one["hits"] == 1
    assert one["priced"] == one["priced_hits"] == int(case not in ("below_floor", "no_price"))
    assert one["roi"] == (.2 if one["priced"] else None)
    if case == "under":
        assert "other:over:2.5" not in lines and one["paired"] == 0
        return
    two = lines["other:over:2.5"]
    assert two["n"] == 1 and two["hits"] == two["priced_hits"] == 0
    assert two["roi"] == (None if case == "no_price" else -1)
    assert review["underdog_profile"]["matched"]["other:over:2.5"]["paired"] == 0
    paired = case in ("both", "home_dog")
    assert one["paired"] == two["paired"] == one["paired_hits"] == int(paired)
    assert two["paired_hits"] == 0
    assert one["roi_paired"] == (.2 if paired else None)
    assert two["roi_paired"] == (-1 if paired else None)
    if case == "both":
        from scripts.market_followup import review as followup
        run = followup(tmp_path, t.date(), t.date(), end + timedelta(days=1))
        assert run["nhl_underdog_totals"]["lines"] == lines
        assert run["nhl_since_launch"]["other:over:2.5"]["hits"] == 0


def test_profile_totals_use_lowest_common_book_not_best_price_or_winner(tmp_path, rows):
    from dataclasses import replace
    from scanners.completed_history import CompletedHistoryStore
    import nhl_market_review as study

    t = NOW.replace(year=2027, month=1, day=2)
    m = replace(nhl.models(rows, NOW)[0], home_win=.55, home_goals=3.1, away_goals=2.8,
                modeled=t, start=t+timedelta(hours=5))
    _dog_history(tmp_path)
    study.capture(tmp_path, [m], t)
    books = panel()
    books[0]["bets"].append(dict(id=11, name="Total - Away", values=[
        dict(value="Over 1.5", odd="1.30"), dict(value="Under 1.5", odd="3.00")]))
    extra = deepcopy(books[0])
    extra["id"] = 4
    extra["bets"][1]["values"][0]["odd"] = "1.65"
    extra["bets"][-1]["values"][0]["odd"] = "1.25"
    low_only = dict(id=1, name="C", bets=[deepcopy(extra["bets"][-1])])
    low_only["bets"][0]["values"][0]["odd"] = "1.22"
    assert study.observe(tmp_path, m, 52, books + [extra, low_only], t)
    end = m.start + timedelta(hours=4)
    store = CompletedHistoryStore(tmp_path / "sports_completed_history.db", clock=lambda: end)
    store.record("NHL", "result", [dict(final("REG", 2, 3), start_time=m.start.isoformat())])
    review = study.report(tmp_path, end)
    lines = review["underdog_totals"]["lines"]
    assert lines["other:over:1.5"]["roi"] == .22
    assert lines["other:over:1.5"]["roi_paired"] == .25
    assert lines["other:over:2.5"]["roi_paired"] == .65
    assert lines["other:over:2.5"]["paired_hits"] == 1
    assert review["underdog_profile"]["matched"]["other:over:2.5"]["winner_hits"] == 0


def test_original_regulation_distribution_and_all_families(rows):
    (model,) = nhl.models(rows, NOW)
    fit = rows[0]["team_sport_snapshot"]["team_sport_forecast"]
    h, a = model.home_goals, model.away_goals
    assert skellam.sf(0, h, a) == pytest.approx(fit["p_home_regulation"], abs=1e-10)
    assert skellam.pmf(0, h, a) == pytest.approx(fit["p_draw_regulation"], abs=1e-10)
    markets = {x.key: x for x in model.markets()}
    assert len(markets) == 15
    assert markets["home:1.5"].chance == pytest.approx(poisson.sf(1, h))
    assert markets["away:2.5"].chance == pytest.approx(poisson.sf(2, a))
    assert markets["total:4.5"].chance == pytest.approx(poisson.sf(4, h + a))
    assert markets["total:7.5"].chance == pytest.approx(poisson.sf(7, h + a))
    assert markets["both:2"].chance == pytest.approx(
        poisson.sf(1, h) * poisson.sf(1, a)
    )
    assert markets["handicap:-1.5"].chance == pytest.approx(skellam.sf(1, h, a))
    assert markets["handicap:+1.5"].chance == pytest.approx(skellam.sf(-2, h, a))
    assert markets["double"].probability == pytest.approx(
        fit["p_draw_regulation"] + max(fit["p_home_regulation"], skellam.cdf(-1, h, a))
    )
    assert markets["winner"].probability == max(row["probability"] for row in rows)
    assert nhl.models(
        [dict(r, reference_quote={"odds": 1.01}) for r in reversed(rows)], NOW
    ) == (model,)


@pytest.mark.parametrize(
    "mutation", ["reverse", "time", "partial", "duplicate", "source", "modeled"]
)
def test_requires_single_complete_valid_pair(rows, mutation):
    if mutation == "reverse":
        rows[0]["competitor_a_id"] = "8"
    if mutation == "partial":
        rows.pop()
    if mutation == "duplicate":
        rows.append(rows[0])
    if mutation == "time":
        rows[1]["scheduled_start"] = NOW.isoformat()
    if mutation == "source":
        rows[1]["fixture_source"] = "API-Hockey"
    if mutation == "modeled":
        rows[1]["probability"] = 0.98
    assert nhl.models(rows, NOW) == ()
    assert nhl.models(rows, OVERNIGHT) == ()


def final(period="SO", h=3, a=2):
    return dict(
        provider="NHL",
        event_id="2026020001",
        start_time=OVERNIGHT.isoformat(),
        status="completed",
        home_team="NJD",
        away_team="MTL",
        home_team_id="1",
        away_team_id="8",
        winner_side="home" if h > a else "away",
        home_score=h,
        away_score=a,
        last_period_type=period,
        result_scope="including_overtime_shootout",
        sport="ice_hockey",
        competition="NHL",
        result_observed_at=(OVERNIGHT + timedelta(hours=3)).isoformat(),
    )


@pytest.mark.parametrize("period", ["OT", "SO", "REG"])
def test_period_scopes(rows, period):
    (model,) = nhl.models(rows, NOW)
    score = model.score(final(period))
    assert score == (3 if period == "REG" else 2, 2, True)
    lines = {line.key: line for line in model.markets()}
    assert lines["winner"].occurred(score)
    assert lines["home:2.5"].occurred(score) == (period == "REG")
    assert lines["total:4.5"].occurred(score) == (period == "REG")
    assert lines["both:2"].occurred(score)
    assert not lines["handicap:-1.5"].occurred(score)
    assert lines["handicap:+1.5"].occurred(score)
    assert not lines["both:2"].occurred(model.score(final(period, 2, 1)))
    assert not lines["handicap:+1.5"].occurred(model.score(final("REG", 1, 3)))


@pytest.mark.parametrize(
    "bad",
    [
        dict(last_period_type=""),
        dict(home_score=5),
        dict(away_team_id="9"),
        dict(start_time=NOW.isoformat()),
        dict(winner_side="away"),
        dict(status="retracted"),
        dict(result_observed_at=NOW.isoformat()),
        dict(home_score=True),
    ],
)
def test_settlement_rejects_bad_period_or_binding(rows, bad):
    (model,) = nhl.models(rows, NOW)
    assert model.score(dict(final(), **bad)) is None


def panel():
    def market(i, name, labels, prices=("1.20", "2.10")):
        return dict(
            id=i,
            name=name,
            values=[dict(value=v, odd=p) for v, p in zip(labels, prices)],
        )

    pair = ("Over 2.5", "Under 2.5")
    return [
        dict(
            id=8,
            name="A",
            bets=[
                market(10, "Total - Home", pair),
                market(11, "Total - Away", pair, ("1.98", "1.19")),
                market(52, "Over/Under (Reg Time)", ("Over 5.5", "Under 5.5")),
                market(
                    53,
                    "Asian Handicap (Reg Time)",
                    ("Home -1.5", "Away -1.5"),
                    ("2.15", "1.70"),
                ),
                market(
                    9,
                    "Double Chance",
                    ("Home/Draw", "Home/Away", "Draw/Away"),
                    ("1.44", "1.19", "1.51"),
                ),
                market(2, "Home/Away", ("Home", "Away")),
                market(5, "Both Teams To Score", ("Yes", "No")),
                market(55, "Away Team Total Goals (Including OT)", pair),
                market(4, "Over/Under", ("Over 4.5", "Under 4.5")),
                market(14, "Over/Under (1st Period)", ("Over 4.5", "Under 4.5")),
            ],
        )
    ]


def test_exact_offer_pairs_no_surrogates():
    from nhl_market_review import prices

    assert prices(panel()) == {
        "home:2.5": {8: (1.2, 2.1)},
        "away:2.5": {8: (1.98, 1.19)},
        "total:5.5": {8: (1.2, 2.1)},
        "handicap:-1.5": {8: (2.15, 1.70)},
        "double": {8: (1.44, 1.51)},
        "winner": {8: (1.2, 2.1)},
    }


@pytest.mark.parametrize(
    "change", ["name", "nan", "missing", "id", "conflict", "reversed_handicap"]
)
def test_wrong_market_does_not_supply_a_price(change):
    from nhl_market_review import prices

    books = panel()
    m = books[0]["bets"][0]
    if change == "name":
        m["name"] += " (1st Period)"
    if change == "nan":
        m["values"][0]["odd"] = "NaN"
    if change == "missing":
        m["values"].pop()
    if change == "id":
        m["id"] = 54
    if change == "conflict":
        books.append(deepcopy(books[0]))
        m["values"][0]["odd"] = "1.7"
    if change == "reversed_handicap":
        books[0]["bets"][3]["values"][1]["value"] = "Away +1.5"
        assert "handicap:-1.5" not in prices(books)
        return
    assert "home:2.5" not in prices(books)
    assert "away:2.5" in prices(books)


def test_roi_first_observation_once_no_later_cherry_pick(tmp_path, rows):
    from nhl_market_review import capture, observe, report, floors
    from scanners.completed_history import CompletedHistoryStore

    (model,) = nhl.models(rows, NOW)
    end = OVERNIGHT + timedelta(hours=4)
    stamp = NOW + timedelta(minutes=1)
    assert capture(tmp_path, [model], NOW) == 1
    assert capture(tmp_path, [model], stamp) == 0
    book = panel()
    for m in book[0]["bets"]:
        for v in m["values"]:
            v["odd"] = "1.20"
    assert observe(tmp_path, model, 271, book, stamp)
    assert not observe(tmp_path, model, 271, book, OVERNIGHT)
    assert not observe(tmp_path, model, 271, book, NOW - timedelta(seconds=1))
    for m in book[0]["bets"]:
        for v in m["values"]:
            v["odd"] = "1.199999999"
    later = stamp + timedelta(hours=1)
    assert observe(tmp_path, model, 271, book, later)
    assert floors(tmp_path, [model], stamp)[model.identity] == set()
    assert "home:2.5" in floors(tmp_path, [model], later)[model.identity]
    store = CompletedHistoryStore(
        tmp_path / "sports_completed_history.db", clock=lambda: end
    )
    store.record("NHL", "game", [dict(final(), provider_event_id=model.event)])
    assert report(tmp_path, end - timedelta(seconds=1))["settled"] == 0
    result = report(tmp_path, end)
    assert result["settled"] == result["games"] == 1
    lines = result["lines"]
    assert lines["both:2"]["n"] == 1 and lines["both:2"]["priced"] == 0
    assert lines["both:2"]["roi"] is None
    assert lines["winner"]["priced"] == 1
    assert lines["total:5.5"]["paired"] == 1
    assert lines["total:5.5"]["winner_roi_paired"] == lines["winner"]["roi"]
    for line in model.markets():
        if line.key in {"home:2.5", "total:5.5", "winner", "double"}:
            expected = 0.2 if line.hit(model.score(final())) else -1
            assert lines[line.key]["net"] == pytest.approx(expected)
            assert lines[line.key]["roi"] == pytest.approx(expected)


@pytest.fixture
def price_run(tmp_path, rows):
    from types import SimpleNamespace
    import team_sport_prices as pricing
    from test_team_sport_prices import Governor
    from test_nhl_refresh import schedule
    from wettfinder_automation import SCHEDULED_PRICE_DUE_GAP

    page = schedule()
    for role, place, club in [
        ("homeTeam", "New Jersey", "Devils"),
        ("awayTeam", "Montreal", "Canadiens"),
    ]:
        page["gameWeek"][0]["games"][1][role].update(
            placeName={"default": place}, commonName={"default": club}
        )
    game = dict(
        id=52,
        date=OVERNIGHT.isoformat(),
        league={"name": "NHL"},
        status={"short": "NS"},
        teams={
            "home": {"name": "New Jersey Devils"},
            "away": {"name": "Montreal Canadiens"},
        },
    )
    calls = []
    offers = [dict(game=deepcopy(game), bookmakers=panel())]

    def get(url, **kwargs):
        if "/schedule/" in url:
            body = page
            calls.append("schedule")
        elif url.endswith("/games"):
            body = dict(errors=[], response=[game])
            calls.append("games")
        else:
            assert url.endswith("/odds") and kwargs["params"] == {"game": 52}
            body = dict(errors=[], response=offers)
            calls.append("odds")
        return SimpleNamespace(status_code=200, headers={}, json=lambda: body)

    def run(now=NOW, *, scheduled=True, regulation=()):
        kwargs = dict(min_gap=SCHEDULED_PRICE_DUE_GAP) if scheduled else {}
        return pricing.refresh_team_sport_prices(
            rows,
            api_key="test",
            path=tmp_path / "quotes.json",
            now=now,
            governor=Governor(),
            get=get,
            nhl_pages=[],
            nhl_regulation=regulation,
            **kwargs,
        )

    return run, calls, offers, page


@pytest.mark.parametrize("different_team", [False, True])
def test_neutral_lines_use_regular_price_group_without_a_winner(rows, price_run, different_team):
    from riskobet_candidates import adapt_research_matchwinner
    from team_sport_prices import snapshot_price_rows
    from test_sports_prematch import event, history

    run, calls, _, page = price_run
    page["gameWeek"][0]["games"][1]["neutralSite"] = True
    game = event("ice_hockey", provider_event_id="2026020001", neutral_site=True,
                 starts_at=OVERNIGHT.isoformat(), source_observed_at=NOW.isoformat(),
                 home_team="NJD", away_team="MTL")
    snapshot = adapt_research_matchwinner("ice_hockey", game, history("ice_hockey"), modeled_at=NOW).snapshot
    rows[:] = snapshot_price_rows([snapshot])
    if different_team:
        page["gameWeek"][0]["games"][1]["awayTeam"]["id"] = 7
    result = run(regulation=[snapshot.to_dict()])["nhl_lines"]
    assert calls == ["schedule", "games", "odds"]
    assert "packet_error" not in result
    assert result["packets"] == int(not different_team)
    assert result["events"]["2026020001"] == ("native_mismatch" if different_team else "recorded")


@pytest.mark.parametrize("clock", ["valid", "missing", "conflicting", "naive", "future"])
def test_night_trial_preserves_only_an_explicit_odds_update_through_normal_cache(
    tmp_path, rows, price_run, clock
):
    from team_sport_prices import load_cached_quote

    run, calls, packets, _ = price_run
    stamp = (NOW - timedelta(minutes=10)).isoformat()
    if clock != "missing":
        packets[0]["update"] = stamp
    if clock == "conflicting":
        packets[0]["updated"] = NOW.isoformat()
    if clock == "naive":
        packets[0]["update"] = "2026-10-16T01:25:00"
    if clock == "future":
        packets[0]["update"] = (NOW + timedelta(seconds=1)).isoformat()
    assert run()["quotes"] == 2
    assert calls == ["schedule", "games", "odds"]
    for row in rows:
        quote = load_cached_quote(row, path=tmp_path/"quotes.json", now=NOW)
        assert not quote.is_fresh(NOW)  # Still not public execution proof.
        assert quote.native_market_partitions
        assert {part.get("provider_updated_at") for part in quote.native_market_partitions} == (
            {stamp} if clock == "valid" else {None})


def test_only_existing_nhl_calls_and_exact_native_id(tmp_path, price_run):
    from nhl_market_review import report

    run, calls, _, _ = price_run
    result = run()
    assert calls == ["schedule", "games", "odds"]
    assert result["quotes"] == 2
    assert report(tmp_path, NOW)["with_offers"] == 1
    assert result["nhl_lines"]["packets"] == 1


@pytest.mark.parametrize("bad", ["", "moved", "wrong_id", "swapped", "started", "duplicate"])
def test_nhl_eight_due_across_midnight_use_binding_not_prices(
    rows, tmp_path, monkeypatch, price_run, bad
):
    from dataclasses import replace
    from types import SimpleNamespace
    import team_sport_prices as pricing
    from test_team_sport_prices import Governor
    from wettfinder_automation import SCHEDULED_PRICE_DUE_GAP

    _, _, offers, page = price_run
    prototype = page["gameWeek"][0]["games"][1]
    base, = nhl.models(rows, NOW)
    all_rows, models, games, native, calls = [], [], {}, [], []
    day = (NOW + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    for i, hour in enumerate([-4, -1, -2, 0, 0, 0, 1, 19]):
        start = day + timedelta(hours=hour, minutes=i)
        event = str(2026020612 + i)
        models.append(replace(base, event=event, start=start))
        for r in rows:
            cid = f"{event}-{r['selected_competitor']}"
            all_rows.append(dict(r, provider_event_id=event, scheduled_start=start.isoformat(),
                                 key=cid, candidate_id=cid))
        games[i+100] = dict(deepcopy(offers[0]["game"]), id=i+100, date=start.isoformat())
        native.append(dict(deepcopy(prototype), id=int(event), startTimeUTC=start.isoformat()))
    monkeypatch.setattr(nhl, "models", lambda rs, now: tuple(models[:len(rs)//2]))

    class Minute(Governor):
        def recent_request_count(self, **kwargs):
            return len(calls)

    def get(url, **kwargs):
        if "/schedule/" in url:
            data = {"gameWeek": [{"games": native}]}
        elif url.endswith("/games"):
            date = kwargs["params"]["date"]
            calls.append(("games", date))
            data = {"response": [g for g in games.values() if g["date"].startswith(date)]}
        else:
            api_id = kwargs["params"]["game"]
            calls.append(("odds", api_id))
            g = deepcopy(games[api_id])
            if api_id == 100 and tick != NOW:
                if bad == "moved":
                    g["date"] = games[101]["date"]
                if bad == "wrong_id":
                    g["id"] = 101
                if bad == "swapped":
                    g["teams"]["home"], g["teams"]["away"] = g["teams"]["away"], g["teams"]["home"]
                if bad == "started":
                    g["status"]["short"] = "P1"
            data = {"response": [dict(game=g, bookmakers=panel())] * (
                2 if bad == "duplicate" and api_id == 100 and tick != NOW else 1)}
        return SimpleNamespace(status_code=200, headers={}, json=lambda: data)

    def run(rs):
        calls.clear()
        return pricing.refresh_team_sport_prices(
            rs, api_key="test", now=tick, path=tmp_path / "quotes.json",
            get=get, governor=Minute(), nhl_pages=[], min_gap=SCHEDULED_PRICE_DUE_GAP,
        )

    tick = NOW
    assert run(all_rows[:14])["nhl_lines"]["packets"] == 7
    tick += timedelta(hours=3)
    result = run(all_rows)
    assert len(calls) <= 9
    assert sorted(k for kind, k in calls if kind == "odds") == list(range(100, 108))
    state = result["nhl_lines"]
    assert state["odds_requests"] == 8
    assert state["reused_ids"] == 3
    assert state["events"]["2026020619"] == "recorded"
    assert state["packets"] == (7 if bad else 8)
    assert result["quotes"] == (14 if bad else 16)
    assert not result["budget_deferred"]
    assert run(all_rows)["checked"] == 0 and not calls


@pytest.mark.parametrize("bad", ["missing", "id", "stale", "clock", "side", "invalid"])
def test_id_reuse_requires_both_prices_from_same_bound_event(price_run, rows, tmp_path, bad):
    import json
    from team_sport_prices import _verified_nhl_id

    price_run[0]()
    doc = json.loads((tmp_path / "quotes.json").read_text())
    later = NOW + timedelta(hours=3)
    assert _verified_nhl_id(rows, doc, later) == 52
    item = next(iter(doc["quotes"].values()))
    if bad == "missing":
        doc["quotes"].popitem()
    if bad == "id":
        item["quote"]["provider_event_id"] = "53"
    if bad == "stale":
        later = NOW + timedelta(hours=25)
    if bad == "clock":
        item["quote"]["fetched_at"] = (NOW + timedelta(seconds=1)).isoformat()
    if bad == "side":
        item["binding"][4] = "ZZZ"
    if bad == "invalid":
        for entry in doc["quotes"].values():
            entry["quote"]["provider_event_id"] = "-1"
    assert _verified_nhl_id(rows, doc, later) is None


def test_different_provider_id_cannot_poison_existing_study(tmp_path, rows):
    from nhl_market_review import capture, observe, report

    (model,) = nhl.models(rows, NOW)
    capture(tmp_path, [model], NOW)
    assert observe(tmp_path, model, 11, panel(), NOW)
    assert not observe(tmp_path, model, 12, panel(), NOW + timedelta(hours=3))
    assert report(tmp_path, NOW + timedelta(hours=4))["with_offers"] == 1


@pytest.mark.parametrize("early,due", [(1.157392, True), (900, True), (900.001, False)])
def test_nhl_timer_jitter_one_attempt_per_slot(price_run, early, due):
    run, calls, _, _ = price_run
    run()
    calls.clear()
    tick = NOW + timedelta(hours=3, seconds=-early)
    assert run(tick, scheduled=False)["checked"] == 0
    assert not calls
    result = run(tick)
    assert result["checked"] == int(due)
    assert calls == (["schedule", "games", "odds"] if due else [])
    state = result["nhl_lines"]
    assert state["events"]["2026020001"] == ("recorded" if due else "cooldown")
    assert state["packets"] == int(due)
    if due:
        calls.clear()
        assert run(tick + timedelta(seconds=2))["checked"] == 0
        assert not calls


@pytest.mark.parametrize(
    "case,reason",
    [
        ("empty", "empty_response"),
        ("duplicate", "ambiguous_response"),
        ("wrong_game", "game_mismatch"),
        ("missing_book", "no_bookmakers"),
        ("wrong_scope", "no_matching_market"),
        ("partial", "invalid_price_pair"),
        ("wrong_id", "native_mismatch"),
    ],
)
def test_no_silent_nhl_price_gaps(tmp_path, price_run, case, reason):
    from nhl_market_review import report

    run, calls, offers, page = price_run
    book = offers[0]["bookmakers"][0]
    if case == "empty":
        offers.clear()
    if case == "duplicate":
        offers.append(deepcopy(offers[0]))
    if case == "wrong_game":
        offers[0]["game"]["id"] += 1
    if case == "missing_book":
        offers[0]["bookmakers"] = []
    if case == "wrong_scope":
        book["bets"] = book["bets"][6:]
    if case == "partial":
        book["bets"] = book["bets"][:1]
        book["bets"][0]["values"].pop()
    if case == "wrong_id":
        page["gameWeek"][0]["games"][1]["awayTeam"]["id"] += 1
    book["name"] = "never-write-the-provider-response"
    state = run()["nhl_lines"]
    assert calls == ["schedule", "games", "odds"]
    assert state["events"] == {"2026020001": reason}
    assert "never-write" not in str(state)
    assert state["packets"] == 0
    assert report(tmp_path, NOW)["with_offers"] == 0


def test_changed_native_team_cannot_seed_next_binding(price_run):
    run, _, _, page = price_run
    page["gameWeek"][0]["games"][1]["awayTeam"]["id"] += 1
    result = run()
    assert result["nhl_lines"]["events"]["2026020001"] == "native_mismatch"
    assert result["quotes"] == 0


def test_no_odds_request_when_budget_declines(price_run, monkeypatch):
    from api_budget import APIBudgetExceeded
    from test_team_sport_prices import Governor

    reserve = Governor.reserve
    def refuse(self, **kwargs):
        if kwargs["endpoint"] == "odds":
            raise APIBudgetExceeded("test")
        return reserve(self, **kwargs)

    monkeypatch.setattr(Governor, "reserve", refuse)
    run, calls, _, _ = price_run
    info = run()["nhl_lines"]
    assert calls == ["schedule", "games"]
    assert info["requested"] == [] and info["odds_requests"] == 0
    assert info["coverage"] == {}


def test_current_packet_measured_against_first_forecast(tmp_path, rows):
    from dataclasses import replace
    from nhl_market_review import capture, observe, run_coverage

    (base,) = nhl.models(rows, NOW)
    original = replace(base, home_win=0.6, home_goals=3.0, away_goals=2.7)
    revised = replace(base, home_win=0.4, modeled=NOW + timedelta(hours=1))
    stamp = NOW + timedelta(hours=3)
    assert capture(tmp_path, [original], NOW) == 1
    assert capture(tmp_path, [revised], stamp) == 0
    books = panel()
    books[0]["bets"][0]["values"] = [
        {"value": side+" 1.5", "odd": "1.20"} for side in ("Over", "Under")
    ]
    assert observe(tmp_path, revised, 271, books, stamp)
    info = run_coverage(tmp_path, {revised: stamp})
    assert info["pick:over:1.5"]["paired"] == 1


def test_open_prices_count_pairs_without_claiming_results(price_run, tmp_path):
    from nhl_market_review import report

    run, _, offers, _ = price_run
    book = offers[0]["bookmakers"][0]
    other = deepcopy(book)
    other["id"] = 9
    other["bets"] = [book["bets"].pop(2)]  # total only, no paired winner
    offers[0]["bookmakers"].append(other)
    for v in book["bets"][0]["values"]:
        v["odd"] = "1.19"
    for mkt in book["bets"][0:2]:
        mkt["values"].extend([dict(value=side+" 1.5", odd="1.20") for side in ("Over", "Under")])
    run()
    out = report(tmp_path, NOW)
    assert out["settled"] == 0 and out["by_pick"] == {}
    cover = out["coverage"]
    assert cover["pick:over:1.5"] == dict(n=1, missing=0, below_floor=0, priced=1, paired=1)
    assert cover["team"]["n"] == 6 and cover["team"]["below_floor"] >= 1
    assert cover["total"] == dict(n=4, missing=3, below_floor=0, priced=1, paired=0)
    assert cover["both"] == dict(n=1, missing=1, below_floor=0, priced=0, paired=0)


def test_this_run_not_cumulative_and_never_infer_two_each(price_run):
    run, _, offers, _ = price_run
    book = offers[0]["bookmakers"][0]
    for market in book["bets"][:2]:
        market["values"].extend(
            dict(value=side+" 1.5", odd="1.20") for side in ("Over", "Under")
        )
    first = run()["nhl_lines"]
    assert first["coverage"]["pick:over:1.5"]["paired"] == 1
    assert first["coverage"]["both"]["missing"] == 1
    assert first["coverage"]["both"]["priced"] == 0
    assert first["both_2plus"] == {"2026020001": "no_exact_market"}
    assert first["coverage"]["team"]["paired_games"] == 1
    assert first["coverage"]["team"]["paired"] > 1
    assert first["coverage"]["team"]["priced_games"] == 1
    for market in book["bets"][:2]:
        for value in market["values"]:
            value["odd"] = "1.19"
    second = run(NOW + timedelta(hours=3))["nhl_lines"]
    assert second["coverage"]["pick:over:1.5"]["below_floor"] == 1
    assert second["coverage"]["pick:over:1.5"]["paired"] == 0
    assert second["coverage"]["team"]["priced_games"] == 0
    assert second["coverage"]["team"]["paired_games"] == 0


def test_no_common_winner_or_exact_both_price_is_not_below_floor(price_run):
    run, _, offers, _ = price_run
    book = offers[0]["bookmakers"][0]
    book["bets"] = [market for market in book["bets"] if market["id"] != 2]
    book["bets"].append(dict(id=991, name="Both Teams To Score 2+ Goals", values=[]))
    study = run()["nhl_lines"]
    assert study["coverage"]["total"]["unpaired"] == 1
    assert study["coverage"]["total"]["below_floor"] == 0
    assert study["both_2plus"] == {"2026020001": "unverified_candidate"}
    assert study["coverage"]["both"]["priced"] == 0
    assert "Both Teams To Score" not in str(study)


@pytest.mark.price_policy("floor")
def test_nhl_cards_share_game_not_h2h_reference_or_receipt(rows, tmp_path):
    import wettfinder_surface as ui
    from ev_signal_sources import ModelSignal
    from nhl_market_review import capture, observe

    signals = [
        ModelSignal(
            event_label=row["event"],
            **{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__},
        )
        for row in rows
    ]
    cards = [(s, ui.build_wettfinder_card(s, now=NOW)) for s in signals]
    additional = ui.build_nhl_line_cards(cards, tmp_path, now=NOW)
    assert len(additional) == 14
    assert len({c.key for c in additional}) == 14
    assert all(
        c.display_only
        and not c.highlight_eligible
        and not c.confirmed_tip
        and c.reference_quote is None
        and not c.can_check_manual_quote
        and c.observed_odds is None
        for c in additional
    )
    home = next(c for c in additional if c.key.endswith(":home:2.5"))
    html = ui.render_wettfinder_row_html(home)
    assert "New Jersey Devils" in home.selection and "60 Min" in html
    assert "Montreal Canadiens" in html or "Montréal Canadiens" in html
    base = [c for s, c in cards]
    catalog = ui.compose_wettfinder_catalog(base + list(additional))
    (group,) = ui.ordered_wettfinder_games(ui.wettfinder_overview(catalog))
    assert group.cards[0] in base and len(group.cards) == 15
    assert not {x.key for x in additional}.intersection(
        x.key for x in catalog.event_leads
    )
    for family, count in [
        ("Teamtore", 2),
        ("Gesamttore", 1),
        ("Handicap", 1),
        ("Doppelte Chance", 1),
        ("Beide Teams 2+", 1),
        ("Sieger & Ergebnis", 1),
    ]:
        assert family in ui.wettfinder_market_families("Eishockey")
        assert (
            len(ui.best_wettfinder_by_market(catalog, family=family).additional)
            == count
        )
    (model,) = nhl.models(rows, NOW)
    capture(tmp_path, [model], NOW)
    books = panel()
    for v in books[0]["bets"][0]["values"]:
        v["odd"] = "1.19"
    observe(tmp_path, model, 52, books, NOW)
    allowed = ui.build_nhl_line_cards(cards, tmp_path, now=NOW)
    assert home.key not in {c.key for c in allowed}
    assert ui.build_nhl_line_cards(cards[:1], tmp_path, now=NOW) == ()
    assert ui.build_nhl_line_cards(cards, tmp_path, now=OVERNIGHT) == ()


def test_regular_review_after_settlement_only(tmp_path, monkeypatch, capsys):
    from test_football_compound_offers import scheduled_job

    assert "nhl_lines_review" not in scheduled_job(
        monkeypatch, tmp_path, capsys, systemd=False
    )
    assert (
        scheduled_job(monkeypatch, tmp_path, capsys)["nhl_lines_review"]["games"] == 0
    )
    assert not list(tmp_path.iterdir())


@pytest.mark.price_policy("floor")
def test_nhl_live_view_projections_not_tips(rows, monkeypatch, tmp_path):
    import ev_signal_sources
    import test_handball_wettfinder_ui as viewer
    from ev_signal_sources import ModelSignal

    monkeypatch.setattr(
        ev_signal_sources, "AUTOMATED_WETTFINDER_PATH", tmp_path / "daily.json"
    )
    signals = [
        ModelSignal(
            event_label=row["event"],
            **{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__},
        )
        for row in rows
    ]
    page = viewer._render(monkeypatch, (), normal=signals, instant=NOW)
    assert "Teamtore" in page.html and "Gesamttore" in page.html
    assert "Beide Teams 2+" in page.html and "Doppelte Chance" in page.html
    assert not any(k.startswith("nhl:") for _, group, _ in page.receipts for k in group)


def test_nightly_captures_unpriced_games_only_after_canonical_publication(
    rows, tmp_path, monkeypatch
):
    import wettfinder_automation as job
    from nhl_market_review import report
    from datetime import datetime

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(job, "datetime", Clock)
    monkeypatch.setattr(job, "STATE_PATH", tmp_path / "daily.json")
    monkeypatch.setattr("nhl_trial_log.after_publication", lambda *_: None)
    document = dict(model_candidates=rows, nhl_context_capture={"games": 1})
    job.write_state(document, tmp_path / "manual.json")
    assert not report(tmp_path, NOW)["games"]
    job.write_state(document, job.STATE_PATH)
    assert report(tmp_path, NOW)["games"] == 1


def test_late_model_keeps_observed_floor_not_early_offer_as_own_entry(rows, tmp_path):
    from dataclasses import replace
    from nhl_market_review import capture, observe, floors

    (model,) = nhl.models(rows, NOW)
    # US west-coast night: the event is still pending after the 24-hour mark.
    model = replace(model, start=NOW + timedelta(hours=25))
    assert capture(tmp_path, [model], NOW)
    books = panel()
    for v in books[0]["bets"][2]["values"]:
        v["odd"] = "1.19"
    observe(tmp_path, model, 52, books, NOW)
    revised = replace(model, modeled=NOW + timedelta(minutes=1))
    assert "total:5.5" in floors(tmp_path, [revised], revised.modeled)[model.identity]
    boundary = NOW + timedelta(hours=24)
    assert "total:5.5" in floors(tmp_path, [revised], boundary)[model.identity]
    later = boundary + timedelta(microseconds=1)
    assert "total:5.5" not in floors(tmp_path, [revised], later)[model.identity]


def test_first_panel_below_floor_stays_out_even_when_price_rises(tmp_path, rows):
    from nhl_market_review import capture, observe, report
    from scanners.completed_history import CompletedHistoryStore

    (model,) = nhl.models(rows, NOW)
    end = OVERNIGHT + timedelta(hours=4)
    capture(tmp_path, [model], NOW)
    book = panel()
    other = deepcopy(book[0])
    other["id"] = 25
    other["bets"] = other["bets"][:2]
    for v in other["bets"][0]["values"]:
        v["odd"] = "1.19"
    book[0]["bets"] = book[0]["bets"][5:6]
    observe(tmp_path, model, 271, [*book, other], NOW)
    observe(tmp_path, model, 271, panel(), NOW + timedelta(hours=1))
    store = CompletedHistoryStore(
        tmp_path / "sports_completed_history.db", clock=lambda: end
    )
    store.record("NHL", "game", [dict(final(), provider_event_id=model.event)])
    lines = report(tmp_path, end)["lines"]
    assert lines["home:2.5"]["priced"] == 0
    assert lines["home:2.5"]["below_floor"] == 1
    assert lines["home:2.5"]["roi"] is None
    assert lines["away:2.5"]["paired"] == 0
    assert lines["total:5.5"]["paired"] == 1
    assert lines["both:2"]["no_offer"] == 1


@pytest.mark.price_policy("floor")
def test_team_name_punctuation_survives_localised_goal_numbers(
    rows, monkeypatch, tmp_path
):
    import wettfinder_surface as ui
    from ev_signal_sources import ModelSignal

    monkeypatch.setattr(
        "sports_identity_media.participant_display_name",
        lambda kind, name, **kw: (
            "St. Louis Blues" if name == "NJD" else "Montréal Canadiens"
        ),
    )
    signals = [
        ModelSignal(
            event_label=row["event"],
            **{k: v for k, v in row.items() if k in ModelSignal.__dataclass_fields__},
        )
        for row in rows
    ]
    additional = ui.build_nhl_line_cards(
        [(s, None) for s in signals], tmp_path, now=NOW
    )
    line = next(c for c in additional if c.key.endswith(":home:1.5"))
    assert "St. Louis Blues" in line.analysis_basis
    assert "St. Louis Blues" in line.selection and "1,5 Tore" in line.selection
