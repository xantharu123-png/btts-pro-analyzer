"""Bounded read-only view of exact joint football forecasts and observed odds."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path

from betting_math import MINIMUM_RECOMMENDED_DECIMAL_ODDS
from runtime_paths import atomic_write_text


FILENAME = 'wettfinder_football_compounds.json'
MAX_GAMES = 300
MAX_BYTES = 9_000_000
_FAMILIES = {
    'RESULT_BTTS_': 'Resultat & beide Teams treffen',
    'RESULT_TOTAL_': 'Resultat & Gesamttore',
    'RESULT_RANGE_': 'Resultat & Torbereich',
}
_DC_YES = {
    'RESULT_BTTS_12_YES': 'Kein Remis (12)',
    'RESULT_BTTS_1X_YES': 'Heimsieg oder Remis (1X)',
    'RESULT_BTTS_X2_YES': 'Auswärtssieg oder Remis (X2)',
}


def _specs():
    from challenge_engine import COMPOUND_GOAL_MARKET_SPECS
    return {spec.key: spec for spec in COMPOUND_GOAL_MARKET_SPECS}


def _clock(value):
    try:
        clock = datetime.fromisoformat(value) if isinstance(value, str) and len(value) <= 40 else value
        return clock.astimezone(timezone.utc) if isinstance(clock, datetime) and clock.utcoffset() is not None else None
    except (ValueError, OverflowError):
        return None


def _positive(raw):
    return type(raw) is int and 0 < raw < 2**63


def compound_fixture_identity(record):
    """Exact schedule and ordered team IDs, not a team string or bare ID."""
    if not isinstance(record, Mapping):
        return None
    fixture = record.get('fixture_id')
    home = record.get('home_id', record.get('home_team_id'))
    away = record.get('away_id', record.get('away_team_id'))
    start = _clock(record.get('scheduled_start'))
    if start is None or not all(_positive(v) for v in (fixture, home, away)) or home == away:
        return None
    return fixture, home, away, start.isoformat()


def _packet(record, specs, now):
    ident = compound_fixture_identity(record)
    if ident is None or not _positive(record.get('league_id')):
        return None
    fixture, home, away, scheduled = ident
    start = _clock(scheduled)
    modeled = _clock(record.get('modeled_at'))
    version, scope = record.get('model_version'), record.get('model_scope')
    if (modeled is None or not now - timedelta(hours=54) <= modeled <= now < start <= now + timedelta(days=3)
            or not isinstance(version, str) or not 1 <= len(version) <= 150
            or not isinstance(scope, str) or not 1 <= len(scope) <= 80):
        return None
    raw = record.get('probabilities')
    if not isinstance(raw, dict) or not 1 <= len(raw) <= len(specs):
        return None
    if any(key not in specs or type(p) not in (float, int) or not 0 <= p <= 1 for key, p in raw.items()):
        return None
    return dict(fixture_id=fixture, home_id=home, away_id=away, league_id=record['league_id'],
                scheduled_start=scheduled, modeled_at=modeled.isoformat(), model_version=version,
                model_scope=scope, probabilities={key: round(p, 9) for key, p in raw.items()})


def _observed_quote(raw, record, *, now):
    if (compound_fixture_identity(raw) != compound_fixture_identity(record)
            or not isinstance(raw.get('market_key'), str)
            or raw.get('market_key') not in record['probabilities']):
        return None
    key = raw['market_key']
    odds = raw.get('odds')
    if type(odds) not in (float, int) or not 1 < odds <= 1000:
        return None
    observed = _clock(raw.get('observed_at'))
    fetched = _clock(raw.get('fetched_at'))
    if observed is None or fetched is None or not now - timedelta(hours=24) < observed <= fetched <= now:
        return None
    return {k: record[k] for k in ('fixture_id', 'home_id', 'away_id', 'scheduled_start')} | {
        'market_key': key, 'odds': odds, 'observed_at': observed.isoformat(), 'fetched_at': fetched.isoformat(),
    }


def _quotes_for_records(records, quotes, now):
    for raw in quotes:
        record = records.get(compound_fixture_identity(raw))
        if record is None:
            continue
        quote = _observed_quote(raw, record, now=now)
        if quote is None:
            continue
        key = quote['market_key']
        existing = record['quotes'].get(key)
        if existing is None or quote['fetched_at'] > existing['fetched_at']:
            record['quotes'][key] = quote
        elif quote['fetched_at'] == existing['fetched_at'] and quote != existing:
            record['quotes'][key] = {'fetched_at': quote['fetched_at']}  # ambiguous at this observation
    for record in records.values():
        record['quotes'] = {k: v for k, v in record['quotes'].items() if 'odds' in v}


def _packets(packets, *, now):
    specs = _specs()
    unique, ambiguous = {}, set()
    for raw in packets:
        record = _packet(raw, specs, now)
        if record is None:
            continue
        ident = compound_fixture_identity(record)
        existing = unique.get(ident)
        if existing is None or record['modeled_at'] > existing['modeled_at']:
            unique[ident] = record
            ambiguous.discard(ident)
        elif record['modeled_at'] == existing['modeled_at'] and record != existing:
            ambiguous.add(ident)
    earliest = sorted((ident for ident in unique if ident not in ambiguous), key=lambda ident: (ident[3], ident[0]))
    return {ident: unique[ident] | {'quotes': {}} for ident in earliest[:MAX_GAMES]}


def compound_price_targets(packets, requested_rows, *, now, target_models=None):
    """Only those fixtures that have already been selected for an ordinary odds request."""
    ids = {}
    for row in requested_rows:
        ident = compound_fixture_identity(row)
        if ident is not None:
            ids.setdefault(ident[0], set()).add(ident)
    out = []
    for ident, record in _packets(packets, now=now).items():
        if ids.get(ident[0]) != {ident}:
            continue
        if target_models is not None:
            target_models[ident] = record
        fields = {key: record[key] for key in ('fixture_id', 'home_id', 'away_id', 'scheduled_start')}
        out.extend(fields | {'candidate_id': f'compound:{ident[0]}:{key}', 'market_key': key}
                   for key in record['probabilities'])
    return out


def write_football_compounds(path, publication, packets, quotes, *, now):
    created = _clock(publication)
    if created is None or created > now:
        return 0
    rows = list(packets)
    records = _packets(rows, now=now)
    _quotes_for_records(records, (*quotes.values(), *(q for row in rows if isinstance(row, dict)
        and isinstance(row.get('quotes'), dict) for q in row['quotes'].values())), now)
    payload = json.dumps({'version': 1, 'publication': created.isoformat(), 'games': list(records.values())},
                         separators=(',', ':'), allow_nan=False)
    if len(payload.encode('utf-8')) > MAX_BYTES:
        return 0
    atomic_write_text(Path(path), payload)
    return len(records)


def load_football_compounds(path, publication, *, now):
    published = _clock(publication)
    if published is None:
        return {}
    try:
        with Path(path).open(encoding='utf-8') as handle:
            raw = handle.read(MAX_BYTES + 1)
        doc = json.loads(raw) if len(raw) <= MAX_BYTES else None
    except (OSError, ValueError, RecursionError):
        return {}
    if (not isinstance(doc, dict) or type(doc.get('version')) is not int or doc['version'] != 1
            or _clock(doc.get('publication')) != published or published > now
            or not isinstance(rows := doc.get('games'), list) or len(rows) > MAX_GAMES):
        return {}
    records = _packets(rows, now=now)
    _quotes_for_records(records, (q for row in rows if isinstance(row, dict)
        and isinstance(row.get('quotes'), dict) for q in row['quotes'].values()), now)
    return records


def _corner_anchors(forecasts, now):
    """The validated football signals carry the catalog label, not a league ID."""
    from ev_signal_sources import row_competition
    from league_catalog import LEAGUE_BY_ID

    leagues = {}
    for league in LEAGUE_BY_ID:
        leagues.setdefault(row_competition({'league_id': league}), []).append(league)
    anchors = {}
    for signal in forecasts:
        if getattr(signal, 'sport', None) not in ('Fußball', 'Fussball'):
            continue
        row = vars(signal)
        key = compound_fixture_identity(row)
        version = row.get('model_version')
        ids = leagues.get(row.get('competition'), [])
        if (not key or len(ids) != 1 or row.get('model_scope') != 'same_competition'
                or not isinstance(version, str) or not version.strip()
                or not now < _clock(key[3]) <= now + timedelta(days=3)):
            continue
        anchor = dict(model_version=version, model_scope='same_competition', league_id=ids[0],
                      probabilities={}, quotes={})
        if anchors.setdefault(key, anchor) != anchor:
            anchors[key] = None
    return {key: anchor for key, anchor in anchors.items() if anchor}


def load_compound_view(path, publication, *, now, forecasts=()):
    """Enrich the display only. The price worker still reads the original packets."""
    from corner_joint_review import models_for_analysis

    published = _clock(publication)
    if published is None or not now - timedelta(hours=54) <= published <= now:
        return {}
    records = load_football_compounds(path, publication, now=now)
    anchors = _corner_anchors(forecasts, now) if forecasts else records
    anchors = dict(sorted(anchors.items(), key=lambda item: item[0][3])[:MAX_GAMES])
    for key, ps in models_for_analysis(Path(path).parent, anchors, now=now).items():
        anchor = anchors[key]
        record = records.setdefault(key, anchor)
        if all(record[k] == anchor[k] for k in ('league_id', 'model_scope', 'model_version')):
            record['corner_probabilities'] = ps
    return records


def _de(value, digits):
    return f'{value:.{digits}f}'.replace('.', ',')


def _model_sections(record):
    """Joint probabilities, with no price gating, re-ranking or manufactured prices."""
    probabilities = record['probabilities']
    groups = {'Doppelte Chance + beide treffen: Ja': [
        (label, probabilities[key]) for key, label in _DC_YES.items() if key in probabilities
    ]}
    corners = record.get('corner_probabilities', {})
    for family, heading, sides in (
        ('GOALS', 'Spielausgang + Gesamtecken', ('Heimsieg', 'Auswärtssieg')),
        ('CORNERS', 'Eckballmehrheit + Gesamtecken', ('Heimteam mehr Ecken', 'Gastteam mehr Ecken')),
    ):
        groups[heading] = [
            (f'{label} · {direction} {line},5 Ecken', corners[key])
            for side, label in zip(('HOME', 'AWAY'), sides)
            for line in (9, 10)
            for op, direction in (('UNDER', 'unter'), ('OVER', 'über'))
            if (key := f'{family}_{side}_{op}_{line}_5') in corners
        ]
    for heading, entries in groups.items():
        if not entries:
            continue
        body = ''.join(f'<tr><th scope="row">{label}</th><td>{_de(100*p, 1)} %</td></tr>'
                       for label, p in sorted(entries, key=lambda entry: -entry[1]))
        yield (f'<details><summary>{heading}</summary><table><thead><tr>'
               f'<th scope="col">Auswahl</th><th scope="col">Modell</th>'
               f'</tr></thead><tbody>{body}</tbody></table></details>')


def render_football_compound_html(record):
    """A per-game model table, never a wager selector or artificial current offer."""
    specs, sections = _specs(), list(_model_sections(record))
    prices = record['quotes']
    for prefix, heading in _FAMILIES.items():
        entries = []
        for key, p in record['probabilities'].items():
            if key in _DC_YES or not key.startswith(prefix):
                continue
            found = prices.get(key)
            if found is not None and found['odds'] < MINIMUM_RECOMMENDED_DECIMAL_ODDS:
                continue
            entries.append((key, p, found))
        if not entries:
            continue
        show_price = any(price for _, _, price in entries)
        body = []
        for key, p, price in sorted(entries, key=lambda item: -item[1]):
            label = escape(specs[key].selection.replace('-', '–'))
            odds = f'<td>{_de(price["odds"], 2) if price else ""}</td>' if show_price else ''
            body.append(f'<tr><th scope="row">{label}</th><td>{_de(100*p, 1)} %</td>{odds}</tr>')
        price_head = '<th scope="col">Letzte Quote</th>' if show_price else ''
        sections.append(f'<details><summary>{escape(heading)}</summary><table><thead><tr>'
                        f'<th scope="col">Auswahl</th><th scope="col">Modell</th>{price_head}'
                        f'</tr></thead><tbody>{"".join(body)}</tbody></table></details>')
    if not sections:
        return ''
    return ('<section class="form-goal-markets"><h5>Kombimärkte – Modellübersicht</h5>'
            '<small>Reguläre Spielzeit · keine Tippempfehlung</small>' + ''.join(sections) + '</section>')
