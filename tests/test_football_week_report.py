from datetime import timedelta

import pytest

from context_training_helpers import detail
from context_observations import append_observation
from context_sources.outcomes import normalize_football_base_input
from football_week import utc
from scripts.football_week_report import (
    load_calendar,
    partition,
    evaluate,
    approved,
    SPLIT,
    END,
)
from test_football_form_comparison import pair


def test_split_is_by_knowledge_not_fixture_day():
    assert (
        partition(SPLIT - timedelta(hours=5), SPLIT - timedelta(hours=1), SPLIT) is None
    )
    assert (
        partition(
            SPLIT - timedelta(days=3),
            SPLIT - timedelta(days=2),
            SPLIT - timedelta(days=1),
        )
        == "train"
    )
    assert partition(SPLIT, SPLIT + timedelta(hours=2), END) is None
    assert (
        partition(SPLIT, SPLIT + timedelta(hours=2), END - timedelta(seconds=1))
        == "test"
    )
    # Closed primary study cannot silently expand when later days are available.
    assert partition(END, END + timedelta(hours=2), END + timedelta(hours=5)) is None
    assert (
        partition(
            END,
            END + timedelta(hours=2),
            END + timedelta(hours=5),
            window=(SPLIT, END, END + timedelta(days=20)),
        )
        == "test"
    )
    with pytest.raises(ValueError):
        partition(SPLIT, END, END + timedelta(hours=1), window=(SPLIT, END, END))


def test_post_window_revisions_do_not_remove_training_examples():
    from scripts.football_week_report import frozen_rows

    def example(fid, at):
        return (fid,) + (None,) * 13 + (at,)

    early = example(1, SPLIT - timedelta(days=2))
    later = example(1, SPLIT)
    tester = example(2, SPLIT)
    future = example(2, END)
    assert list(frozen_rows([early, later, tester, future], SPLIT, END)) == [
        (early, False),
        (later, True),
        (tester, False),
    ]
    assert list(frozen_rows([tester, tester], SPLIT, END)) == [
        (tester, True),
        (tester, True),
    ]


def test_full_report_on_verified_receipts_and_saved_predictions(tmp_path):
    import football_form_comparison as form

    path = tmp_path / "football_form_comparison.db"
    context = tmp_path / "context_models.db"
    for idx, day in enumerate((-6, 1, 8)):
        clock = SPLIT + timedelta(days=day)
        start = clock + timedelta(hours=12)
        info = pair(
            fixture_id=101 + idx,
            league_id=39,
            home_id=1,
            away_id=2,
            kickoff=start.isoformat(),
            captured_at=clock.isoformat(),
        )
        form.append_pairs(path, [info], recorded_at=clock + timedelta(minutes=1))
        for row in [
            detail(101 + idx, start, terminal="NS"),
            detail(200 + idx, clock - timedelta(days=2)),
            detail(300 + idx, clock + timedelta(days=3), terminal="NS"),
        ]:
            seen = clock - timedelta(hours=1)
            append_observation(
                context,
                normalize_football_base_input(row, observed_at=seen),
                observed_at=seen,
            )
        if idx < 2:
            final = detail(101 + idx, start)
            final["score"] = {"fulltime": final["goals"]}
            form.settle_pairs(path, final, observed_at=start + timedelta(hours=2))
    before = context.stat().st_mtime_ns, path.stat().st_mtime_ns
    report = evaluate(tmp_path)
    assert (
        report["test"]["n"] == report["train"] == report["excluded"]["unsettled"] == 1
    )
    assert report["support"]["next"] == 1
    assert report["training_support"]["next"] == 1
    assert not report["approved"]
    late = evaluate(tmp_path, last_minute=True)
    assert late["decision"] == "kickoff_minus_1min" and not late["approved"]
    assert late["support"]["next"] == 1
    assert late["teams"]["total"] == late["teams"]["next"] == 2
    squad = evaluate(tmp_path, squad=True)
    assert not squad["approved"]
    assert squad["support"]["next"] == 1
    assert squad["support"]["concentration"] == 0
    assert squad["test"]["n"] == 1 and squad["train"] == 1
    assert squad["coverage"]["starter_load"] == 1
    assert "depth_gap" in squad["coefficients"]
    assert "starter_load" not in report["coefficients"]
    assert before == (context.stat().st_mtime_ns, path.stat().st_mtime_ns)


def test_no_false_pass_via_single_metric_or_sparse_support():
    fit = dict(n=210, days=11, brier={"high": -0.001}, log_loss={"high": 0.00001})
    support = dict(next=30, rotation=30, cross=30)
    assert not approved(fit, support)
    fit["log_loss"]["high"] = -0.00001
    assert approved(fit, support)
    assert not approved(fit, {**support, "rotation": 29})


def test_separate_forward_validation_needs_full_coverage_and_future_days():
    from scripts.football_week_report import squad_approved

    support = dict(
        next=30,
        rotation=30,
        cross=30,
        core_load=30,
        decision=30,
        concentration=30,
        depth_gap=30,
    )
    metrics = dict(n=210, days=11, brier={"high": -0.001}, log_loss={"high": -0.0001})
    assert not squad_approved(metrics, support, support, SPLIT)
    future = END + timedelta(days=1)
    assert not squad_approved(metrics, support, support, END)
    assert squad_approved(metrics, support, support, future)
    assert not squad_approved(metrics, support, {**support, "core_load": 29}, future)
    assert not squad_approved(metrics, {**support, "depth_gap": 29}, support, future)


def test_calendar_missing_is_not_silent(tmp_path):
    with pytest.raises((OSError, ValueError, RuntimeError)):
        load_calendar(tmp_path / "context_models.db", utc(SPLIT), END)
    assert not list(tmp_path.iterdir())


def test_revision_moved_beyond_report_window_still_replaces_original(tmp_path):
    path = tmp_path / "context.db"
    for when, seen in (
        (SPLIT + timedelta(days=2), SPLIT),
        (END + timedelta(days=10), SPLIT + timedelta(hours=1)),
    ):
        source = detail(5, when, terminal="NS")
        append_observation(
            path,
            normalize_football_base_input(source, observed_at=seen),
            observed_at=seen,
        )
    c = load_calendar(path, SPLIT, END)
    assert utc(c._at(5, SPLIT + timedelta(hours=2))["fixture"]["date"]) > END
