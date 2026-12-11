"""Short, typed card facts with optional native click/touch/keyboard details.

Presentation only: no new data requests, ranking, probabilities or money rules.
Original model notes remain in the analysis object, not in customer HTML.
"""
from dataclasses import dataclass
from datetime import timedelta
from html import escape
import re

from challenge_engine import MARKET_BY_KEY
from forecast_analysis import (
    _clock, _contract, _context_projection, _decimal, _mapping, _percent, _tennis_inputs,
    forecast_highlight_reason, format_model_clock, read_football_analysis,
)
from tennis.surface_evidence import format_surface_evidence
from sports_form import (
    TeamForm, football_forms, tennis_forms, team_forms, render_form_html, form_detail_lines, form_text_lines,
)


@dataclass(frozen=True)
class Fact:
    label: str
    value: str
    details: tuple[str, ...] = ()
    warning: bool = False


@dataclass(frozen=True)
class CompactAnalysis:
    summary: str
    facts: tuple[Fact, ...]
    warnings: tuple[str, ...]
    explanation: tuple[str, ...]
    model_clock: str
    forms: tuple[TeamForm, ...] = ()
    football_goal_history: bool = False
    result_probabilities: tuple[float, float, float] | None = None


# Presentation only, including older in-session cards. Do not rewrite the
# original notes or silently turn unknown/stale sporting facts into confirmations.
_INTERNAL_NOTES = {
    'Verletzungs-/Müdigkeitseffekte nicht belegt',
    'Kader-/Belastungseffekte nicht belegt',
    'Ausfallwirkung nicht eingerechnet',
    'Ausfallwirkung nicht vollständig belegt',
    'Modell noch nicht unabhängig bestätigt',
    'Ligavergleich nicht bestätigt',
}


def _names_line(injuries, side, bucket, count):
    names = injuries.get(side + '_' + bucket + '_names')
    # Legacy mixed lists are exact absences only if no doubtful player was
    # reported. Unknown doubtful count is NOT zero.
    if names is None and bucket == 'missing' and injuries.get(side + '_questionable') == 0:
        names = injuries.get(side + '_names')
    if count == 0:
        return 'keine gemeldet'
    if not names:
        return 'Namen nicht verfügbar'
    if len(names) > count:
        return 'Namen nicht eindeutig zugeordnet'
    suffix = ' (Liste unvollständig)' if len(names) < count else ''
    return ', '.join(names) + suffix


def _injury_details(injuries, home, away):
    lines = []
    for side, team in (('home', home), ('away', away)):
        missing = injuries[side + '_missing']
        lines.append(f'{team} · {missing} Ausfälle: {_names_line(injuries, side, "missing", missing)}')
        doubtful = injuries.get(side + '_questionable')
        if doubtful is not None:
            lines.append(f'{team} · {doubtful} fraglich: {_names_line(injuries, side, "questionable", doubtful)}')
        # Older mixed observations remain useful but must not be presented as
        # an exact list of ruled-out players when status separation is absent.
        if side + '_missing_names' not in injuries and doubtful != 0 and injuries.get(side + '_names'):
            lines.append(f'{team} · gemeldete Spieler, Status nicht einzeln zugeordnet: ' + ', '.join(injuries[side + '_names']))
    lines.append('Kaderstand: ' + format_model_clock(injuries['checked_at']))
    return tuple(lines)


def football_injury_fact(context, home, away, *, now):
    """One typed injury display contract for all football consumer surfaces."""
    context = _mapping(context)
    raw = _mapping(context.get('injuries'))
    if raw.get('availability') == 'not_covered' or raw.get('coverage_available') is False:
        return Fact('Ausfälle', 'nicht abgedeckt',
                    ('Für dieses Spiel liegen keine abgedeckten Verletzungsdaten vor.',), True)
    injuries = _mapping(_context_projection(context).get('injuries'))
    clock = _clock(injuries.get('checked_at'))
    if injuries and (context.get('stale') is True or clock is not None and now-clock > timedelta(minutes=75)):
        return Fact('Ausfälle', 'veraltet', ('Kein aktueller, verifizierter Kaderstand verfügbar.',), True)
    if not injuries or clock is None or not timedelta(0) <= now-clock <= timedelta(minutes=75):
        return Fact('Ausfälle', 'offen', ('Kein aktueller, verifizierter Kaderstand verfügbar.',), True)
    return Fact('Ausfälle', f'{injuries["home_missing"]} Heim · {injuries["away_missing"]} Gast',
                _injury_details(injuries, home, away))


def football_double_chance_name(market_key, home, away, *, with_code=False):
    labels = {'DC_1X': (f'Sieg {home} oder Remis', '1X'),
              'DC_X2': (f'Sieg {away} oder Remis', 'X2'), 'DC_12': ('Kein Remis', '12')}
    if market_key not in labels:
        return None
    label, code = labels[market_key]
    return f'{label} ({code})' if with_code else label


def _double_chance_summary(signal, home, away, result_probabilities):
    key = signal.market_key
    if result_probabilities is None:
        return f'{football_double_chance_name(key, home, away)}: {_percent(signal.probability)} im Modell'
    h, draw, a = result_probabilities
    sides = {'DC_1X': ((f'Sieg {home}', h), ('Remis', draw)),
             'DC_X2': ((f'Sieg {away}', a), ('Remis', draw)),
             'DC_12': ((f'Sieg {home}', h), (f'Sieg {away}', a))}[key]
    return ' + '.join(f'{label}: {_percent(p)}' for label, p in sides) + ' im Modell'


def build_compact_analysis(signal, analysis, *, now, explain_double_chance=False):
    sport = str(signal.sport or '').strip().casefold().replace('ß', 'ss')
    facts, warnings, forms = [], [], ()
    summary = analysis.basis.split('. ', 1)[0].rstrip('.')
    football = sport in {'fussball', 'football'}
    evidence = read_football_analysis(vars(signal), now=now) if football else None
    spec = MARKET_BY_KEY.get(signal.market_key) if football else None
    home, away = signal.home_team or 'Heimteam', signal.away_team or 'Gastteam'
    context = _mapping(evidence.get('context')) if evidence else {}
    basis = _mapping(evidence.get('basis')) if evidence else {}
    vector = basis.get('result_probabilities')  # only the typed, identity-validated projection
    result_probabilities = tuple(vector) if vector is not None else None
    if football:
        forms = football_forms(basis, home, away)
        summary = 'Modellgrundlagen unvollständig'
        if spec and analysis.supported:
            count_market = spec.kind in {'corner_total', 'team_corners', 'yellow_total', 'team_yellow'}
            unit = basis.get('expected_unit') if count_market else 'Tore'
            heading = f'Erwartete {unit}'
            left = basis.get('expected_market_home' if count_market else 'expected_home_goals')
            right = basis.get('expected_market_away' if count_market else 'expected_away_goals')
            if left is not None and right is not None:
                if spec.kind in {'team_total', 'team_range', 'team_corners', 'team_yellow'}:
                    is_home = spec.side.startswith('home')
                    summary = f'{home if is_home else away}: {_decimal(left if is_home else right)} erwartete {unit}'
                else:
                    summary = f'{heading}: {_decimal(left)} : {_decimal(right)} (Heim : Gast)'
                if spec.kind == 'result' and ((spec.side == 'home' and left < right) or (spec.side == 'away' and right < left)):
                    warnings.append('Außenseiter-Szenario')
            national = basis.get('national_samples')
            venue = basis.get('venue_samples')
            if national:
                facts.append(Fact('Basis', f'{national[0]} / {national[1]} A-Länderspiele', (analysis.samples,)))
            elif venue:
                facts.append(Fact('Basis', f'{venue[0]} Heim · {venue[1]} Gast', (analysis.samples,)))
        counter = _contract(spec, home, away)[1] if spec else 'Auswahl tritt nicht ein'
        # The complement belongs to this exact market, not another card's pick.
        # Keep that event visible even while the native fact details are closed.
        facts.insert(0, Fact('Gegenrisiko', f'{counter}: {_percent(1 - signal.probability)}',
                             (counter, 'Modellschätzung, keine gesicherte Wahrscheinlichkeit.')))
        if analysis.supported:
            from football_customer_facts import football_customer_analysis
            customer = football_customer_analysis(signal, now=now)
            if customer:
                if customer.counter_evidence:
                    facts.append(Fact('Gegenargument', 'Spielvergleich', (customer.counter_evidence,)))
                fact_details = dict(customer.fact_details)
                team_goals = spec is not None and spec.kind in {'team_total', 'team_range'}
                leading_market_facts = customer.market_facts[:2 if team_goals else 1]
                if leading_market_facts:
                    # Put the selected market's actual record in the short
                    # check, not just a mean that looks unrelated to the pick.
                    # Keep the fitted mean separate; counts are not a new fit.
                    facts.append(Fact('Torprognose', summary))
                    summary = '  |  '.join(f'{label}: {value}' for label, value in leading_market_facts)
                elif team_goals and (mean := basis.get('expected_home_goals' if spec.side.startswith('home')
                                                       else 'expected_away_goals')) is not None:
                    team = home if spec.side.startswith('home') else away
                    summary = f'Torprognose {team}: {_decimal(mean)} Tore · Spielvergleich nicht belegt'
                facts.extend(Fact(label, value, fact_details.get(label, ()))
                             for label, value in customer.facts
                             if (label, value) not in leading_market_facts)
        if explain_double_chance and spec and spec.kind == 'double_chance':
            summary = _double_chance_summary(signal, home, away, result_probabilities)
        def fresh(axis):
            clock = _clock(axis.get('checked_at'))
            return clock is not None and context.get('stale') is not True and timedelta(0) <= now - clock <= timedelta(minutes=75)
        injury_fact = football_injury_fact(context, home, away, now=now)
        facts.append(injury_fact)
        # The actual injury limitation is already in analysis.caution below;
        # do not repeat it as a standalone alert on every card.
        lineups = _mapping(context.get('lineups'))
        status = lineups.get('status') if fresh(lineups) else None
        lineup_label = {'passed': 'bestätigt', 'pending': 'offen', 'confirmation_due': 'offen',
                        'blocked': 'ungeklärt', 'unavailable': 'offen'}.get(status, 'offen')
        facts.append(Fact('Aufstellung', lineup_label,
                          ('Stand: ' + format_model_clock(lineups.get('checked_at')),
                           'Heim- und Gastaufstellung.' if status == 'passed' else 'Keine vollständig bestätigte Aufstellung.')))
        if signal.model_scope and signal.model_scope not in {
            'same_competition', 'senior_national_pooled',
        }:
            warnings.append('Ligavergleich nicht bestätigt')
    elif sport == 'tennis' and analysis.supported:
        inputs = _tennis_inputs(signal)
        surface = {'hard': 'Hartplatz', 'clay': 'Sand', 'grass': 'Rasen', 'carpet': 'Teppich'}.get(str(inputs.get('surface')).casefold())
        from tennis.surface_evidence import tennis_choice_reason
        reason, counter = tennis_choice_reason(signal.context_evidence,
            signal.competitor_a, signal.competitor_b, signal.selected_competitor,
            signal.probability, modeled_at=signal.modeled_at, market_key=signal.market_key)
        summary = reason or (f'Belag: {surface}' if surface else 'Belag nicht bekannt')
        if reason and surface:
            facts.append(Fact('Belag', surface))
        from tennis.customer_facts import customer_record_facts, customer_record_details, customer_statistics_context
        customer_context = customer_statistics_context(signal.context_evidence,
            signal.competitor_a, signal.competitor_b, modeled_at=signal.modeled_at)
        records = customer_record_facts(customer_context, signal.competitor_a,
            signal.competitor_b, modeled_at=signal.modeled_at)
        details = customer_record_details(customer_context, signal.competitor_a,
            signal.competitor_b, modeled_at=signal.modeled_at)
        forms = tennis_forms(customer_context, records)
        facts.extend(Fact(player, value, (scope, *details.get(player, ()))) for player, value, scope in records)
        surface_evidence = _mapping(_mapping(signal.context_evidence).get('surface_evidence'))
        surface_text = format_surface_evidence(
            surface_evidence, signal.competitor_a, signal.competitor_b
        )
        if not records and surface_text and surface_evidence.get('surface') == inputs.get('surface'):
            players = surface_evidence['players']
            a, b = players['a']['matches'], players['b']['matches']
            facts.append(Fact(
                'Belagspiele', f'{a} / {b}', (surface_text,),
            ))
        if counter:
            facts.append(Fact('Gegenargument', 'Kurzform & Vergleich', (counter,)))
    elif sport in {'e-sport', 'esports', 'basketball', 'eishockey', 'ice_hockey'} and analysis.supported:
        from team_customer_facts import team_customer_explanation
        customer = team_customer_explanation(signal)
        if sport in {'eishockey', 'ice_hockey'} and customer['reasons']:
            # The first typed reason is already the complete shortcheck.
            # Sentence splitting would cut reviewed team names such as St. Louis.
            summary = customer['reasons'][0].rstrip('.')
        forms = team_forms(signal, customer)
        facts.extend(Fact('Letzte Spiele', text.split(': ', 1)[0], (text,))
                     for text in customer['recent'])
        if customer['counterpoint']:
            facts.append(Fact('Gegenargument', 'Gegenseite', (customer['counterpoint'],)))
    elif not analysis.supported:
        summary = 'Modellgrundlagen unvollständig'
        warnings.append('Keine vollständige Begründung verfügbar')
    if not analysis.data_current:
        warnings.append('Datenstand nicht aktuell belegt')
    freshness = forecast_highlight_reason(signal, now=now, analysis=analysis)
    if freshness and freshness != 'Keine exakt zugeordneten Modellgrundlagen' and freshness not in warnings:
        warnings.append(freshness)
    explanation = tuple(part for part in (analysis.basis, analysis.caution, analysis.samples, analysis.data_age) if part)
    return CompactAnalysis(summary, tuple(facts), tuple(warnings), explanation,
                           format_model_clock(signal.modeled_at), forms, football_goal_history=football,
                           result_probabilities=result_probabilities)


def _fact_html(fact):
    summary = f'<span>{escape(fact.label)}</span> <strong>{escape(fact.value)}</strong>'
    tone = ' wf-fact-warning' if fact.warning else ''
    if not fact.details:
        return f'<span class="wf-fact{tone}">{summary}</span>'
    body = ''.join(f'<p>{escape(line)}</p>' for line in fact.details)
    return (f'<details class="wf-fact{tone}"><summary>{summary}</summary>'
            f'<div class="wf-fact-detail">{body}</div></details>')


_RESULT_DATE = re.compile(r'\d{4}-\d{2}-\d{2} · ')


def _form_fact_labels(compact):
    labels = {label for form in compact.forms for label in (form.team, 'Form ' + form.team)}
    if compact.forms:
        labels.add('Letzte Spiele')
    return labels


def compact_analysis_alerts(compact):
    """Customer-visible warnings; internal method notes stay out, as in the card."""
    return tuple(text for text in compact.warnings if text not in _INTERNAL_NOTES)


def compact_analysis_lines(compact):
    """Plain lines for the RisikoBet-style analysis drawer (owner 17.11.2026).

    The same facts the card showed as chips, each with its details, then every known result once. Nothing new
    is derived here; repeated fact lines are dropped and the original order stays.
    """
    form_labels = _form_fact_labels(compact)
    # A football market fact lists the games it counted as its details; the drawer lists every game once, below.
    listed = tuple(prefix for prefix in (f'{form.team} · ' for form in compact.forms)
                   if any(line.startswith(prefix) for line in form_detail_lines(compact.forms)))

    def counted_game(detail):
        # Only a result line („Team · 2026-11-15 · Gegner: 1:0 (…)“). Other details that start with the team,
        # such as the names of absent players („Team · 3 Ausfälle: …“), stay.
        text = str(detail)
        return any(text.startswith(prefix) and _RESULT_DATE.match(text, len(prefix)) for prefix in listed)

    lines = []
    for fact in compact.facts:
        # „Letzte Spiele“ with its sentence is already the line under the table (compact_form_lines).
        if fact.label in form_labels or fact.label == 'Letzte Spiele' and fact.details:
            continue
        headline = f'{fact.label}: {fact.value}'
        lines.append(headline)
        # A detail that only repeats part of its own headline adds nothing in a list of plain lines.
        lines.extend(detail for detail in fact.details
                     if str(detail).strip() not in headline and not counted_game(detail))

    def clean(line):
        return ' '.join(str(line).split())

    facts = tuple(dict.fromkeys(clean(line) for line in lines if str(line).strip()))
    # Result lines are never merged: two equal results are two games.
    return facts + tuple(clean(line) for line in form_detail_lines(compact.forms))


def compact_form_lines(compact):
    """Recent-result lines under the goal table, in the wording of the RisikoBet card (owner 17.11.2026).

    Ice hockey and basketball carry that customer sentence in their „Letzte Spiele“ facts (the generator
    RisikoBet shows too). E-sport facts carry one record per team, not the RisikoBet sentence „Letzte 5
    Serien: …“, which comes from another source with five series. Football and tennis lines are built from the
    validated result rows; tennis with bare totals only (no rows) has no line, its record is in the drawer.
    """
    recent = tuple(str(fact.details[0]) for fact in compact.facts
                   if fact.label == 'Letzte Spiele' and fact.details)
    return recent or form_text_lines(compact.forms)


def render_compact_analysis_html(compact, *, supporting_fact='', instance_key='', show_form=True, show_summary=True):
    form_labels = _form_fact_labels(compact)
    facts = ''.join(_fact_html(fact) for fact in compact.facts if fact.label not in form_labels)
    warnings = ' · '.join(escape(text) for text in compact_analysis_alerts(compact))
    warning_html = f'<p class="wf-analysis-alert">{warnings}</p>' if warnings else ''
    support = f'<p class="wf-analysis-support">{escape(supporting_fact)}</p>' if supporting_fact and show_summary else ''
    summary = f'<p class="wf-analysis-short">{escape(compact.summary)}</p>' if show_summary else ''
    return ('<section class="wf-analysis" aria-label="Kurzcheck">'
            f'{summary}'
            f'{support}'
            f'{render_form_html(compact.forms, instance_key=instance_key, include_goal_ranges=compact.football_goal_history) if show_form else ""}'
            f'<div class="wf-facts">{facts}</div>{warning_html}'
            '</section>')
