from datetime import timedelta
from hashlib import sha256

import pytest

import consumer_tip_history as history
from doublebet_performance_audit import build_doublebet_audit
from test_consumer_tip_performance import AS_OF, NOW, freeze, paths, quote, row, settle


def capture(paths, monkeypatch, surface, rows, *, when=NOW, run='run', policy=None):
    monkeypatch.setattr(history, '_now', lambda: when)
    return history.record_tip_publication(paths[0], surface=surface, rows=rows,
                                          as_of=when, source_run_id=run, policy_version=policy)


def report(paths, **kw):
    return build_doublebet_audit(*paths, from_day='2030-01-01', through_day='2030-01-01', as_of=AS_OF, **kw)


def picks(paths):
    items = [row(i) for i in range(1, 5)]
    for item, offered in zip(items, (2.0, 1.9, 2.2, 2.4)):
        item['reference_quote'] = quote(item, odds=offered)
        item['forecast_id'] = freeze(paths[1], item)
    return items


def test_original_is_not_replaced_by_later_revision_or_repeated_rail(paths, monkeypatch):
    a, b, c, d = picks(paths)
    capture(paths, monkeypatch, 'wettfinder_default_inventory', [a, b, c, d])
    capture(paths, monkeypatch, 'daily3_default_plan', [a], when=NOW+timedelta(seconds=2))
    capture(paths, monkeypatch, 'daily3_rail', [a, b], when=NOW+timedelta(seconds=20))
    capture(paths, monkeypatch, 'daily3_default_plan', [c], when=NOW+timedelta(minutes=5))
    settle(paths[1], monkeypatch, fixture=1, outcome='LOSS')
    settle(paths[1], monkeypatch, fixture=2)
    settle(paths[1], monkeypatch, fixture=3, outcome='VOID')
    before = tuple(sha256(p.read_bytes()).hexdigest() for p in paths)

    audited, = report(paths)['daily']
    assert audited['original']['losses'] == 1
    assert audited['published_later']['wins'] == 1
    assert audited['published_later']['voids'] == 1
    alternatives = audited['quote_comparison']
    assert alternatives['status'] == 'archived_points_only'
    assert alternatives['alternative_catalogue_rows'] == 3
    assert alternatives['valid_single_point_in_band'] == 2
    assert alternatives['valid_single_point_outside_band'] == 1
    assert alternatives['exact_doublebet_eligibility'] == 'not_recorded'
    assert tuple(sha256(p.read_bytes()).hexdigest() for p in paths) == before


@pytest.mark.parametrize('other_time,other_run', [(NOW+timedelta(seconds=10), 'run'),
                                                  (NOW-timedelta(seconds=31), 'run'), (NOW, 'foreign')])
def test_later_old_or_foreign_inventory_cannot_substitute_for_original(paths, monkeypatch, other_time, other_run):
    a, b, *_ = picks(paths)
    capture(paths, monkeypatch, 'wettfinder_default_inventory', [a, b], when=other_time, run=other_run)
    capture(paths, monkeypatch, 'daily3_default_plan', [a])
    audited, = report(paths)['daily']
    assert audited['quote_comparison']['status'] == 'no_contemporaneous_inventory'
    assert audited['original']['open'] == 1


def test_incomplete_first_plan_is_not_reconstructed_from_later_full_plan(paths, monkeypatch):
    a, b, *_ = picks(paths)
    capture(paths, monkeypatch, 'daily3_default_plan', [a, {'not_a_tip': True}])
    capture(paths, monkeypatch, 'daily3_default_plan', [b], when=NOW+timedelta(seconds=1))
    audited, = report(paths)['daily']
    assert audited['plan_status'] == 'incomplete_first_plan'
    assert audited['original']['count'] == 0
    assert audited['published_later']['count'] == 0
    assert audited['unclassified']['count'] == 2


def test_empty_plan_and_unlinked_tip_are_distinct_from_losses(paths, monkeypatch):
    capture(paths, monkeypatch, 'daily3_default_plan', [])
    capture(paths, monkeypatch, 'daily3_rail', [row(50)], when=NOW+timedelta(seconds=1))
    audited, = report(paths)['daily']
    assert audited['plan_status'] == 'original_plan'
    assert audited['original']['count'] == 0
    assert audited['published_later']['unmatched'] == 1
    assert audited['published_later']['losses'] == 0


def test_no_publication_archive_is_not_filled_from_forecasts(paths):
    freeze(paths[1], row())
    audited, = report(paths)['daily']
    assert audited['plan_status'] == 'no_original_plan'
    assert audited['original']['count'] == 0
    assert not paths[0].exists()


def test_quote_coverage_never_conflates_one_fresh_point_with_selector_median(paths, monkeypatch):
    a, b, *_ = picks(paths)
    b['reference_quote'] = quote(b, odds=1.9, clock=NOW-timedelta(hours=2))
    capture(paths, monkeypatch, 'wettfinder_default_inventory', [a, b])
    capture(paths, monkeypatch, 'daily3_default_plan', [a], when=NOW+timedelta(seconds=2))
    audited, = report(paths)['daily']
    assert audited['original_quote_points'] == {'valid_single_points': 1, 'unverified_points': {}}
    assert audited['quote_comparison']['valid_single_point_in_band'] == 0
    assert audited['quote_comparison']['unverified_points'] == {'stale': 1}
    assert audited['quote_comparison']['exact_doublebet_eligibility'] == 'not_recorded'
