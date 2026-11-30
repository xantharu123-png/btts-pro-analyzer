"""Offline Doublebet publication and comparable-price coverage audit (read-only)."""

from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from consumer_tip_history import read_tip_publications
from consumer_tip_performance import _published_quote, _rescheduled_event_starts
from daily3_selection import DOUBLEBET_ODDS_MAX, DOUBLEBET_ODDS_MIN, MAX_LEGS, in_doublebet_band
from selection_performance import _utc, build_selection_performance_report
from tip_publication import bind_forecast_ids


_ZONE = ZoneInfo('Europe/Zurich')
_DEFAULT = 'daily3_default_plan'
_RAIL = 'daily3_rail'
_INVENTORY = 'wettfinder_default_inventory'
# The worker writes inventory and original plan sequentially. Exact run ID and
# a short backward-only interval are necessary; later captures are not substitutes.
_MAX_CAPTURE_APART = timedelta(seconds=30)


def _key(tip):
    return tuple(tip[k] for k in ('sport', 'event_key', 'market_key', 'selection'))


def _day(clock):
    return _utc(clock).astimezone(_ZONE).date()


def _capture_key(publication):
    return _utc(publication['first_observed_at']), publication['publication_id']


def _day_groups(publications, day):
    ordered = sorted(publications, key=_capture_key)
    default = [p for p in ordered if p['surface'] == _DEFAULT]
    plan = default[0] if default else None
    if plan is None:
        status = 'no_original_plan'
    elif len(default) > 1 and _capture_key(default[0])[0] == _capture_key(default[1])[0]:
        status, plan = 'ambiguous_first_plan', None
    elif (not plan['complete'] or any(_day(t['starts_at']) != day for t in plan['tips'])
          or len(plan['tips']) > MAX_LEGS
          or len({(t['sport'], t['event_key']) for t in plan['tips']}) != len(plan['tips'])):
        status, plan = 'incomplete_first_plan', None
    else:
        status = 'original_plan'
    groups = {k: {} for k in ('original', 'published_later', 'unclassified')}
    if plan is not None:
        groups['original'] = {_key(t): (plan, t) for t in plan['tips']}
    seen = set(groups['original'])
    for publication in ordered:
        if publication is plan:
            continue
        later_than_original = plan is not None and _capture_key(publication)[0] > _capture_key(plan)[0]
        group = 'published_later' if later_than_original and publication['complete'] else 'unclassified'
        for tip in publication['tips']:
            if _day(tip['starts_at']) != day or (identity := _key(tip)) in seen:
                continue
            seen.add(identity)
            groups[group][identity] = (publication, tip)
    return plan, status, groups


def _bound_tips(publication, tips, forecast_db):
    capture = _capture_key(publication)[0]
    rebound = bind_forecast_ids(tips, as_of=capture, db_path=forecast_db)
    for tip, bound in zip(tips, rebound, strict=True):
        forecast_id = bound.get('forecast_id')
        # Never trust a saved ID hint that disagrees with the exact join now.
        if (not all(tip.get(key) for key in ('model_version', 'policy_version', 'modeled_at', 'input_cutoff_at'))
                or tip.get('forecast_id', forecast_id) != forecast_id):
            forecast_id = None
        yield tip['tip_id'], forecast_id


def _summarize(group, bindings, scored):
    outcomes = Counter()
    for publication, tip in group.values():
        match = scored.get(bindings.get((publication['publication_id'], tip['tip_id'])))
        if match is None or not match['causal'] or match['invalid_result_evidence']:
            outcome = 'UNMATCHED'
        else:
            actual = _utc(match['effective_start'])
            outcome = (match['outcome'] if _capture_key(publication)[0] < actual
                       and _day(actual) == _day(tip['starts_at']) else 'UNMATCHED')
        outcomes[outcome] += 1
    decided = outcomes['WIN'] + outcomes['LOSS']
    return dict(count=len(group), wins=outcomes['WIN'], losses=outcomes['LOSS'],
                open=outcomes['UNRESOLVED'], voids=outcomes['VOID'], unmatched=outcomes['UNMATCHED'],
                hit_rate=outcomes['WIN']/decided if decided else None)


def _single_point(tip, instant, moved):
    start = _utc(tip['starts_at'])
    starts = moved.get(tip['event_key'], ())
    if starts and starts != {start}:
        return 'rescheduled_or_conflicting', None
    # The archive receipt's offer still has to be fresh and pre-kickoff at
    # the comparison instant, never merely available at a later refresh.
    status, odds = _published_quote(tip, instant, start)
    return ('valid', odds) if status in {'fresh', 'provider_clocked'} else (status, None)


def _quote_points(group, moved):
    counts = Counter(_single_point(tip, _capture_key(publication)[0], moved)[0]
                     for publication, tip in group.values())
    return {'valid_single_points': counts.pop('valid', 0), 'unverified_points': dict(sorted(counts.items()))}


def _quote_comparison(plan, inventories, day, moved):
    output = {'status': 'no_contemporaneous_inventory', 'exact_doublebet_eligibility': 'not_recorded'}
    if plan is None or not plan['source_run_id']:
        return output
    instant = _capture_key(plan)[0]
    nearby = [inv for inv in inventories if inv['complete'] and inv['source_run_id'] == plan['source_run_id']
              and timedelta(0) <= instant-_capture_key(inv)[0] <= _MAX_CAPTURE_APART]
    if len(nearby) != 1:
        return {**output, 'status': 'ambiguous_contemporaneous_inventory' if nearby else output['status']}
    inventory, = nearby
    originals = {_key(t) for t in plan['tips']}
    alternatives = defaultdict(list)
    for tip in inventory['tips']:
        identity = _key(tip)
        if identity not in originals and _day(tip['starts_at']) == day:
            alternatives[identity].append(tip)
    unique = [rows[0] for rows in alternatives.values() if len(rows) == 1]
    coverage = Counter({'ambiguous': len(alternatives)-len(unique)})
    for tip in unique:
        status, odds = _single_point(tip, instant, moved)
        if status != 'valid':
            coverage[status] += 1
        elif in_doublebet_band(odds):
            coverage['in_band'] += 1
        else:
            coverage['outside_band'] += 1
    return {**output, 'status': 'archived_points_only', 'alternative_catalogue_rows': len(alternatives),
            'valid_single_point_in_band': coverage.pop('in_band', 0),
            'valid_single_point_outside_band': coverage.pop('outside_band', 0),
            'unverified_points': {k: n for k, n in sorted(coverage.items()) if n}}


def build_doublebet_audit(history_db, forecast_db, *, from_day, through_day, as_of=None):
    """Grade original/supplementary offers without replaying a missing candidate pool."""
    first, last = date.fromisoformat(from_day), date.fromisoformat(through_day)
    cutoff = _utc(as_of or datetime.now(timezone.utc))
    lower = datetime.combine(first, time.min, _ZONE)
    upper = datetime.combine(last+timedelta(days=1), time.min, _ZONE)
    if not 0 <= (last-first).days <= 30 or upper > cutoff:
        raise ValueError('audit requires at most 31 completed Zurich days')
    publications = defaultdict(list)
    for surface in (_DEFAULT, _RAIL):
        for p in read_tip_publications(history_db, since=lower, until=upper, surface=surface):
            publications[_day(p['first_observed_at'])].append(p)
    inventories = read_tip_publications(history_db, since=lower-_MAX_CAPTURE_APART, until=upper,
                                        surface=_INVENTORY)
    window = [first+timedelta(days=offset) for offset in range((last-first).days+1)]
    grouped = {day: _day_groups(publications[day], day) for day in window}
    batches = {}
    for _, _, groups in grouped.values():
        for group in groups.values():
            for publication, tip in group.values():
                batches.setdefault(publication['publication_id'], (publication, []))[1].append(tip)
    bindings = {(publication_id, tip_id): forecast_id for publication_id, (publication, tips) in batches.items()
                for tip_id, forecast_id in _bound_tips(publication, tips, forecast_db)}
    evidence = build_selection_performance_report(forecast_db, from_day=from_day, through_day=through_day,
        as_of=cutoff, forecast_ids=sorted({key for key in bindings.values() if key is not None}))
    scored = {row['forecast_id']: row for row in evidence['selections']}
    moved = _rescheduled_event_starts(forecast_db, cutoff) if batches else {}
    summary = []
    for day, (plan, status, groups) in grouped.items():
        summary.append({'day': day.isoformat(), 'plan_status': status,
                        **{key: _summarize(group, bindings, scored) for key, group in groups.items()},
                        **{f'{key}_quote_points': _quote_points(groups[key], moved)
                           for key in ('original', 'published_later')},
                        'quote_comparison': _quote_comparison(plan, inventories, day, moved)})
    return {'as_of': cutoff.isoformat(), 'timezone': _ZONE.key,
            'price_band': [DOUBLEBET_ODDS_MIN, DOUBLEBET_ODDS_MAX], 'daily': summary,
            'forecast_integrity_errors': evidence['integrity_error_count'],
            'history_present': Path(history_db).is_file(),
            'limits': ['No betting-account or stake evidence.',
                       'Later published tips are additional distinct outcomes, not observed player replacements.',
                       'A captured valid single-book point is not the median used by the selector.',
                       'The original eligible candidate pool, median, context and sequencing decisions are not archived; '
                       'no exact alternatives, historical strategy result, or recommendation advantage can be inferred.']}


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--history-db', required=True)
    parser.add_argument('--forecast-db', required=True)
    parser.add_argument('--from-day', required=True)
    parser.add_argument('--through-day', required=True)
    parser.add_argument('--as-of')
    print(json.dumps(build_doublebet_audit(**vars(parser.parse_args())), indent=2, allow_nan=False))
