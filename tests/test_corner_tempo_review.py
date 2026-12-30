from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

import corner_joint_model as model
import corner_joint_review as joint
from tests.test_corner_joint_model import NOW, game

START = NOW + timedelta(days=1)
AFTER = START + timedelta(hours=2)


def packet(tmp_path, monkeypatch, missing=False):
    import corner_tempo_review as tempo

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(joint, "datetime", Clock)
    target, history = game(6, future=True), [game(i) for i in range(6)]
    identity = dict(
        kickoff=START, fixture_id=206, home_team_id=2, away_team_id=1, league_id=78
    )
    rows, loads = [], []
    sink = tempo.Capture(tmp_path, rows.append)

    def load(path, *, as_of):
        assert path == tmp_path / "live_stat_archive.db" and as_of == NOW
        loads.append(True)
        return ()

    def variants(profiles, x, **ids):
        assert ids == dict(league=78, season=2026, home=2, away=1)
        if missing:
            return None
        return (x[:12] + (x[12] + 1,) + x[13:], x[:12] + (x[12] + 2,) + x[13:])

    monkeypatch.setattr(tempo, "load_profiles", load)
    monkeypatch.setattr(tempo, "variants", variants)
    for _ in range(2):
        joint.capture_model(sink, target, identity, history)
    assert len(loads) == 1 and len(rows) == 2
    assert rows[0]["probabilities"] == model.predict(target, history, as_of=NOW)
    return rows[0]


def settle(folder):
    match = game(6, future=True)
    match["fixture"]["status"]["short"] = "FT"
    match["goals"] = match["score"]["fulltime"] = dict(home=2, away=1)
    stats = [
        dict(team=dict(id=i), statistics=[dict(type="Corner Kicks", value=c)])
        for i, c in [(2, 6), (1, 4)]
    ]
    joint.settle(folder, match, stats, observed_at=AFTER)


def test_freeze_and_grade_both_families_once_in_daily_review(tmp_path, monkeypatch):
    row = packet(tmp_path, monkeypatch)
    raw, state = row["tempo"]
    assert len(raw) == len(state) == 16 and raw != state != row["probabilities"]
    joint.save(tmp_path, [row], [], now=NOW)
    joint.save(
        tmp_path, [dict(row, tempo=(state, raw))], [], now=NOW + timedelta(minutes=2)
    )
    settle(tmp_path)
    import corner_tempo_review as tempo

    assert tempo.report(tmp_path, now=START)["pending"] == 1
    joint.write_review(tmp_path, now=AFTER)
    data = json.loads((tmp_path / "corner_joint_review.json").read_text())["tempo"]
    assert data["fixtures"] == data["settled"] == 1
    for family in ("CORNERS", "GOALS"):
        assert data["verdict"][family] == "pending"
        for variant, ps in [
            ("v1", row["probabilities"]),
            ("raw", raw),
            ("state", state),
        ]:
            # home won and had more corners; ten total lands on over 9.5 and under 10.5.
            loss = (
                sum(
                    (
                        p
                        - int(
                            k
                            in {family + "_HOME_OVER_9_5", family + "_HOME_UNDER_10_5"}
                        )
                    )
                    ** 2
                    for k, p in ps.items()
                    if k.startswith(family + "_")
                )
                / 8
            )
            assert data["overall"][family][variant]["brier"] == pytest.approx(loss)


@pytest.mark.parametrize(
    "issue",
    ["no_profile", "replaced", "old", "late", "mismatch", "corrupt", "conflict"],
)
def test_no_unpaired_or_retrospective_score(tmp_path, monkeypatch, issue):
    row = packet(tmp_path, monkeypatch, missing=issue == "no_profile")
    import corner_tempo_review as tempo

    if issue == "old":
        joint.save(
            tmp_path, [{k: v for k, v in row.items() if k != "tempo"}], [], now=NOW
        )
        row["modeled"] = NOW + timedelta(minutes=1)
    if issue == "corrupt":
        row["tempo"] = ({}, row["probabilities"])
    joint.save(
        tmp_path,
        [row],
        [],
        now=START if issue == "late" else NOW + timedelta(minutes=2),
    )
    settle(tmp_path)
    if issue in ("replaced", "mismatch", "conflict"):
        with closing(sqlite3.connect(tmp_path / joint.DB)) as db, db:
            db.execute(
                {
                    "replaced": "UPDATE models SET ps='{}'",
                    "mismatch": "UPDATE models SET away=9",
                    "conflict": "UPDATE models SET conflict=1",
                }[issue]
            )
    assert tempo.report(tmp_path, now=AFTER)["settled"] == 0
    if issue in ("replaced", "mismatch", "conflict"):
        audit = tempo.report(tmp_path, now=AFTER)
        assert audit["excluded"] == 1
        assert audit["blocks"][0]["weeks"] == ["2026-W50"]


def test_tempo_store_failure_does_not_block_normal_model(tmp_path, monkeypatch):
    row = packet(tmp_path, monkeypatch)
    import corner_tempo_review as tempo

    with closing(sqlite3.connect(tmp_path / tempo.DB)) as db, db:
        db.execute("CREATE TABLE unrelated(k INTEGER)")
    joint.save(tmp_path, [row], [], now=NOW)
    settle(tmp_path)
    assert joint.write_review(tmp_path, now=AFTER)["settled"] == 1
    data = json.loads((tmp_path / "corner_joint_review.json").read_text())
    assert data["tempo"]["status"] == "unavailable"


def test_changed_fixture_is_not_a_new_pair(tmp_path, monkeypatch):
    import corner_tempo_review as tempo

    row = packet(tmp_path, monkeypatch)
    joint.save(tmp_path, [{k: v for k, v in row.items() if k != "tempo"}], [], now=NOW)
    joint.save(tmp_path, [dict(row, home=7)], [], now=NOW + timedelta(minutes=1))
    assert not (tmp_path / tempo.DB).exists()


def test_swapping_two_valid_projections_cannot_change_the_winner(tmp_path, monkeypatch):
    import corner_tempo_review as tempo

    row = packet(tmp_path, monkeypatch)
    joint.save(tmp_path, [row], [], now=NOW)
    settle(tmp_path)
    with closing(sqlite3.connect(tmp_path / tempo.DB)) as db, db:
        db.execute("UPDATE comparison SET raw=state,state=raw")
    report = tempo.report(tmp_path, now=AFTER)
    assert report["excluded"] == 1 and report["settled"] == 0


def test_normal_publication_with_real_profiles_no_quotes(tmp_path, monkeypatch):
    from tests.test_corner_tempo_profiles import _game
    from market_consensus import CompoundQuotes
    import wettfinder_automation as wf
    import corner_tempo_review as tempo

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(joint, "datetime", Clock)
    path = tmp_path / "live_stat_archive.db"
    _game(path, 701, 1, 2, league=78)
    _game(path, 702, 4, 5, gain=(2, 1))
    quotes = CompoundQuotes()
    sink = tempo.Capture(tmp_path, quotes.corner_models.append)
    target, history = game(6, future=True), [game(i) for i in range(6)]
    identity = dict(
        kickoff=START, fixture_id=206, home_team_id=2, away_team_id=1, league_id=78
    )
    joint.capture_model(sink, target, identity, history)
    wf._publish_special_football_prices(
        tmp_path / "wettfinder_latest.json", quotes, now=NOW
    )
    assert not quotes.corner_models
    assert tempo.report(tmp_path, now=NOW)["pending"] == 1
    settle(tmp_path)
    report = joint.write_review(tmp_path, now=AFTER)
    assert report["priced_fixtures"] == 0
    assert report["tempo"]["settled"] == 1
    assert (
        len({x["brier"] for x in report["tempo"]["overall"]["CORNERS"].values()}) == 3
    )
