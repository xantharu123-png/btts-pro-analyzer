import pytest

from scripts.live_phase_profile import fit


def game(fid, score=(3, 1), ht=(1, 0), extra=5, day="2026-10-01"):
    def pair(h, a):
        return {"home": h, "away": a}

    return {"fixture": {"id": fid, "status": {"short": "FT", "extra": extra},
                        "date": day + "T15:00:00+00:00"},
            "league": {"id": 13}, "goals": pair(*score),
            "score": {"fulltime": pair(*score), "halftime": pair(*ht)}}


def test_profile_freezes_distinct_final_scores_before_cutoff_and_never_zero_fills_time():
    training = [game(1), game(1), game(2, extra=None), game(3, day="2026-11-01"),
                game(4, ht=(4, 0)), game(5) | {"goals": {"home": 7, "away": 9}}]
    assert fit(training) == {13: [2, 2, 0, 4, 2, 1, 5]}
    assert fit([game(1), game(1, score=(4, 1))]) == {}


def test_later_archives_cannot_rewrite_training_fixtures(tmp_path, monkeypatch):
    from scripts.live_phase_profile import histories
    import pickle
    import runtime_paths

    monkeypatch.chdir(tmp_path)
    cache = tmp_path / ".shadow_cache"
    cache.mkdir()
    for month, score in [(10, (3, 1)), (11, (4, 1))]:
        (cache / f"history_13_2026_2026-{month}-20.pkl").write_bytes(pickle.dumps([game(1, score=score)]))
    monkeypatch.setattr(runtime_paths, "open_trusted_pickle", lambda path: path.open("rb"))
    assert fit(histories()) == {13: [1, 1, 0, 2, 1, 1, 5]}


def test_holdout_uses_later_games_in_training_leagues_once_with_same_target():
    from scripts.live_phase_profile import check_halftime

    later = game(2, score=(1, 0), ht=(0, 0), day="2026-11-10") | {"league": {"id": 39}}
    other = game(3, day="2026-11-12") | {"league": {"id": 999999}}
    history = game(1) | {"league": {"id": 39}}
    scores = check_halftime([history, later, other, later])
    assert scores["all"]["anchor"]["settled"] == scores["all"]["pooled"]["hits"] == 1
    assert scores["zero"] == scores["all"]
    assert scores["all"]["anchor"]["brier"] != scores["all"]["pooled"]["brier"]
