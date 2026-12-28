from __future__ import annotations

from contextlib import AbstractContextManager
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import re

import pytest

import riskobet_ui as ui
from riskobet_domain import (
    ContextState,
    EventModelSnapshot,
    EvidenceStage,
    FactorEvidence,
    FactorRole,
    RiskCandidate,
)
from riskobet_surface import SPORT_FILTERS, RiskBetPriceOverlay, build_riskobet_card


START = datetime(2030, 1, 2, 18, 0, tzinfo=timezone.utc)
MODELED = START - timedelta(hours=2)


@pytest.fixture(autouse=True)
def _offline_price_and_publication_boundaries(monkeypatch):
    # Rendering test views must not read production prices or append publication receipts.
    # Layout tests enter at the already-validated overlay contract. Native
    # event/market/book/clock validation runs in the price-source tests; no
    # publication or selection gate is replaced here.
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)
    monkeypatch.setattr("tip_publication.record_riskobet_catalog", lambda *_args, **_kwargs: None)


class _Context(AbstractContextManager):
    def __init__(self, streamlit, kind, key):
        self.streamlit = streamlit
        self.kind = kind
        self.key = key

    def __enter__(self):
        self.streamlit.context_stack.append((self.kind, self.key))
        return self.streamlit

    def __exit__(self, *_args):
        assert self.streamlit.context_stack.pop() == (self.kind, self.key)
        return False


class RecordingStreamlit:
    def __init__(self, *, session_state=None, widget_values=None):
        self.session_state = dict(session_state or {})
        self.widget_values = dict(widget_values or {})
        self.context_stack = []
        self.containers = []
        self.column_groups = []
        self.expanders = []
        self.popovers = []
        self.segmented_controls = []
        self.text_inputs = []
        self.messages = []
        self.markdown_calls = []
        self.event_log = []

    def container(self, *, key=None, **_kwargs):
        self.containers.append(key)
        return _Context(self, "container", key)

    def columns(self, spec, **_kwargs):
        count = spec if isinstance(spec, int) else len(spec)
        group = tuple(f"column-{len(self.column_groups)}-{i}" for i in range(count))
        self.column_groups.append((spec, group))
        return tuple(_Context(self, "column", key) for key in group)

    def expander(self, label, *, expanded=False, key=None, **_kwargs):
        self.expanders.append((label, expanded, key))
        self.event_log.append(("expander", key))
        return _Context(self, "expander", key)

    def popover(self, label, **_kwargs):
        self.popovers.append(label)
        self.event_log.append(("popover", label))
        return _Context(self, "popover", label)

    def segmented_control(self, label, options, *, default=None, key=None, **_kwargs):
        options = tuple(options)
        self.segmented_controls.append((label, options, default, key))
        return self.widget_values.get(key, default)

    def selectbox(self, label, options, *, index=0, key=None, **_kwargs):
        return self.widget_values.get(key, tuple(options)[index])

    def text_input(self, label, *, key=None, **_kwargs):
        self.text_inputs.append((label, key))
        return self.widget_values.get(key, self.session_state.get(key, ""))

    def _message(self, kind, value):
        self.messages.append((kind, value, tuple(self.context_stack)))
        self.event_log.append((kind, value))

    def caption(self, value, **_kwargs):
        self._message("caption", value)

    def error(self, value, **_kwargs):
        self._message("error", value)

    def info(self, value, **_kwargs):
        self._message("info", value)

    def warning(self, value, **_kwargs):
        self._message("warning", value)

    def subheader(self, value, **_kwargs):
        self._message("subheader", value)

    def write(self, value, **_kwargs):
        self._message("write", value)

    def markdown(self, value, **kwargs):
        self.markdown_calls.append((value, kwargs, tuple(self.context_stack)))
        self._message("markdown", value)


def _bundle(
    key: str,
    *,
    sport: str = "football",
    stage: EvidenceStage = EvidenceStage.SHADOW,
    model_probability: float | None = 0.36,
    cautious_probability: float | None = 0.30,
    market_key: str = "underdog_win",
) -> tuple[EventModelSnapshot, RiskCandidate]:
    missing = ("Belastbare aktuelle Kerndaten",) if model_probability is None else ()
    factor = FactorEvidence(
        factor_key=f"form-{key}",
        summary=f"Formfaktor für {key}",
        source="internal-provider-secret",
        observed_at=MODELED - timedelta(hours=1),
        imported_at=MODELED,
        fresh_until=START,
        coverage=0.8,
        sample_size=20,
        role=FactorRole.MODEL,
    )
    checks = tuple(FactorEvidence(factor_key=f"football_context_0_{axis}",
        summary=f"Synthetic original {axis} check", source="api-football-context",
        observed_at=MODELED-timedelta(minutes=10), imported_at=MODELED,
        fresh_until=START, role=FactorRole.DISPLAY_ONLY)
        for axis in ("h2h", "weather", "injuries")) if sport == "football" else ()
    snapshot = EventModelSnapshot(
        event_key=f"event-{key}",
        sport=sport,
        competition=f"Liga {key}",
        event_label=f"Außenseiter {key} vs Favorit {key}",
        starts_at=START,
        modeled_at=MODELED,
        input_cutoff_at=MODELED - timedelta(minutes=5),
        model_version="risk-model-v1",
        input_hash=hashlib.sha256(key.encode("utf-8")).hexdigest(),
        factors=(factor, *checks),
        missing_core_data=missing,
    )
    candidate = RiskCandidate(
        snapshot_id=snapshot.snapshot_id,
        event_key=snapshot.event_key,
        sport=snapshot.sport,
        competition=snapshot.competition,
        event_label=snapshot.event_label,
        starts_at=snapshot.starts_at,
        market_key=market_key,
        market_label="Außenseitersieg",
        selection_key=f"selection-{key}",
        selection_label=f"Sieg Außenseiter {key}",
        model_probability=model_probability,
        cautious_probability=cautious_probability,
        stage=stage,
        context_state=(
            ContextState.OPEN
            if model_probability is None
            else ContextState.FRESH
        ),
        policy_version="risk-policy-v1",
        pros=(f"Positiver Matchup-Faktor {key}",),
        cons=(f"Favorit bleibt stärker {key}",),
        missing_core_data=missing,
        settlement_contract=(
            None if stage is EvidenceStage.RESEARCH else "match-winner-v1"
        ),
    )
    return snapshot, candidate


def _payload(*bundles, status="COMPLETE", errors=()):
    return {
        "schema_version": 1,
        "run_id": "run_" + ("b" * 64),
        "started_at": (MODELED - timedelta(minutes=1)).isoformat(),
        "completed_at": MODELED.isoformat(),
        "status": status,
        "snapshots": [snapshot.to_dict() for snapshot, _candidate in bundles],
        "candidates": [
            {
                **candidate.to_dict(),
                "featured": False,
                "stage_history": [],
                "settlements": [],
            }
            for _snapshot, candidate in bundles
        ],
        "errors": list(errors),
    }


def _legacy_tsitsipas_etcheverry_bundle():
    """Synthetic immutable bundle using the exact user-reported legacy copy."""
    snapshot, candidate = _bundle('user-reported-tsitsipas', sport='tennis',
        market_key='over_2_5_sets', model_probability=0.50, cautious_probability=0.40)
    tsitsipas = ('Stefanos Tsitsipas: 3/5 · 6/10 Siege (Hartplatz · letzte 5 / 10 erfasste Spiele · '
                '02.08.2026–30.08.2026 · K.-o.-Runden einschließlich Qualifikation).')
    etcheverry = ('Tomas Martin Etcheverry: 3/5 · 4/10 Siege (Hartplatz · letzte 5 / 10 erfasste Spiele · '
                 '18.03.2026–23.09.2026 · K.-o.-Runden einschließlich Qualifikation).')
    simulation = 'Die Serve-Simulation weist 50.0% für drei Sätze aus.'
    assumption = 'Das Modell setzt ein regulär beendetes Best-of-3-Match voraus.'
    observations = (
        'Stefanos Tsitsipas: zuletzt 2 beobachtete Sätze.',
        'Stefanos Tsitsipas: jüngstes beobachtetes Ergebnis seit 3.5 Stunden bestätigt; '
        'unvollständige Historie belegt keine tatsächliche Erholungsdauer.',
        'Tomas Martin Etcheverry: jüngstes beobachtetes Ergebnis seit 99.5 Stunden bestätigt; '
        'unvollständige Historie belegt keine tatsächliche Erholungsdauer.',
    )
    values = (
        ('tennis_calibrated_match_model', simulation, FactorRole.MODEL),
        ('tennis_surface_evidence', tsitsipas + ' ' + etcheverry, FactorRole.DISPLAY_ONLY),
        ('customer_recent_a', tsitsipas, FactorRole.DISPLAY_ONLY),
        ('customer_recent_b', etcheverry, FactorRole.DISPLAY_ONLY),
        *((f'tennis_workload_a_{index}', value, FactorRole.DISPLAY_ONLY)
          for index, value in enumerate(observations)),
    )
    snapshot = replace(snapshot, event_label='Stefanos Tsitsipas vs Tomas Martin Etcheverry',
        competition='ATP · synthetischer Prüffall',
        factors=tuple(replace(snapshot.factors[0], factor_key=key, summary=value, role=role)
                      for key, value, role in values))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id,
        event_label=snapshot.event_label, competition=snapshot.competition,
        market_label='Über 2,5 Sätze', selection_label='Über 2,5 Sätze',
        context_state=ContextState.PARTIAL, pros=(simulation,), cons=(assumption,))
    return snapshot, candidate


def _view(*bundles, status="COMPLETE") -> ui.RiskBetView:
    snapshots = {snapshot.snapshot_id: snapshot for snapshot, _ in bundles}
    candidates = tuple(candidate for _, candidate in bundles)
    return ui.RiskBetView(
        run_id="run_" + ("c" * 64),
        status=status,
        started_at=MODELED - timedelta(minutes=1),
        completed_at=MODELED,
        candidates=candidates,
        cards=tuple(build_riskobet_card(candidate, snapshot=snapshots[candidate.snapshot_id], now=MODELED)
                    for candidate in candidates),
        snapshots=snapshots,
    )


def _checked_price_overlays(candidates, snapshots, *, now):
    # Explicit observed-offer contract, not a successful no-quote attempt.
    # Keep the fixture's original clock instead of renewing it on a UI rerun.
    original = {snapshot.snapshot_id: snapshot for snapshot in snapshots}
    return {candidate.candidate_id: RiskBetPriceOverlay(candidate_id=candidate.candidate_id,
        status='AVAILABLE', observed_odds=1.50, bookmaker='Synthetic verified offer',
        observed_at=original[candidate.snapshot_id].modeled_at.isoformat(),
        fetched_at=original[candidate.snapshot_id].modeled_at.isoformat(),
        checked_at=original[candidate.snapshot_id].modeled_at.isoformat(),
        price_check_current=True, publication_eligible=True)
        for candidate in candidates}


def test_unpriced_model_is_retained_but_not_rendered_as_a_public_tip(monkeypatch):
    view = _view(_bundle('unknown-price'))
    before = deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)
    monkeypatch.setattr(ui, 'load_riskobet_view', lambda _path=None: view)
    monkeypatch.setattr(ui, 'load_shared_price_overlays', lambda *_a, **_kw: {})
    ui.render_riskobet(now=MODELED)
    assert _rendered_candidate_ids(fake) == []
    assert view == before and len(view.candidates) == 1


def _all_text(fake: RecordingStreamlit) -> str:
    return "\n".join(str(value) for _kind, value, _context in fake.messages)


def _rendered_candidate_ids(fake: RecordingStreamlit) -> list[str]:
    result = []
    for markup, _kwargs, _context in fake.markdown_calls:
        match = re.search(r'data-key="([^"]+)"', markup)
        if match:
            result.append(match.group(1))
    return result


def test_load_uses_read_latest_without_initialising_db_or_provider(monkeypatch, tmp_path):
    bundle = _bundle("load")
    expected_payload = _payload(bundle)
    seen = []

    monkeypatch.setattr(
        ui.RiskBetStore,
        "__init__",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("read-only page must not initialise SQLite")
        ),
    )
    monkeypatch.setattr(
        ui.RiskBetStore,
        "read_latest",
        lambda self: seen.append(self.latest_path) or expected_payload,
    )

    path = tmp_path / "latest.json"
    view = ui.load_riskobet_view(path)

    assert view is not None
    assert seen == [path]
    assert isinstance(view.candidates[0], RiskCandidate)
    assert "requests" not in ui.__dict__


@pytest.mark.parametrize('sport', ['basketball', 'ice_hockey'])
def test_team_sport_snapshot_does_not_break_entire_consumer_page(monkeypatch,sport):
    from test_team_sport_forecasts import _snapshot
    team_snapshot = _snapshot(sport)
    payload = _payload(_bundle('football-existing'))
    payload['snapshots'].append(team_snapshot.to_dict())
    monkeypatch.setattr(ui,'_read_latest',lambda *_: payload)
    view = ui.load_riskobet_view()
    assert len(view.snapshots) == 2
    assert view.snapshots[team_snapshot.snapshot_id] == team_snapshot
    assert len(view.candidates) == 1
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui,'st',fake)
    ui.render_riskobet()
    assert not any(kind == 'error' for kind,_,_ in fake.messages)
    assert _rendered_candidate_ids(fake) == [view.candidates[0].candidate_id]


@pytest.mark.parametrize('problem', ['identity', 'nested_field', 'unbound_event'])
def test_team_sport_snapshot_reader_keeps_strict_validation(problem):
    from test_team_sport_forecasts import _snapshot
    payload = _snapshot().to_dict()
    if problem == 'identity':
        payload['snapshot_id'] = 'forged'
    elif problem == 'nested_field':
        payload['team_sport_forecast']['unrecognised'] = 'not allowed'
    else:
        payload['team_sport_forecast']['provider_event_id'] = 'another-event'
    with pytest.raises(ui.RiskBetViewError):
        ui._snapshot(payload)


def test_default_load_recovers_from_backed_up_database_without_initialising_store(
    monkeypatch,
):
    bundle = _bundle("recovery")
    expected_payload = _payload(bundle)
    seen = []
    monkeypatch.setattr(
        ui.RiskBetStore,
        "__init__",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("consumer recovery must stay read-only")
        ),
    )
    monkeypatch.setattr(ui.RiskBetStore, "read_latest", lambda _self: None)
    monkeypatch.setattr(
        ui.RiskBetStore,
        "recover_latest_from_database",
        lambda path: seen.append(path) or expected_payload,
    )

    view = ui.load_riskobet_view()

    assert view is not None
    assert seen == [ui.DEFAULT_DB_PATH]
    assert view.candidates[0].event_key == bundle[1].event_key


def test_hydration_rejects_unknown_or_forged_candidate_content(monkeypatch):
    bundle = _bundle("strict")
    unknown = _payload(bundle)
    unknown["candidates"][0]["provider_debug"] = "secret"
    monkeypatch.setattr(ui.RiskBetStore, "read_latest", lambda _self: unknown)

    with pytest.raises(ui.RiskBetViewError, match="schema version"):
        ui.load_riskobet_view()

    forged = _payload(bundle)
    forged["candidates"][0]["candidate_id"] = "candidate_" + ("0" * 64)
    monkeypatch.setattr(ui.RiskBetStore, "read_latest", lambda _self: forged)
    with pytest.raises(ui.RiskBetViewError, match="identity mismatch"):
        ui.load_riskobet_view()


def test_partial_summary_is_safe_and_never_exposes_internal_errors(monkeypatch):
    bundle = _bundle("partial")
    payload = _payload(
        bundle,
        status="PARTIAL",
        errors=("provider API token=secret failed in league 999",),
    )
    monkeypatch.setattr(ui.RiskBetStore, "read_latest", lambda _self: payload)
    view = ui.load_riskobet_view()
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    text = _all_text(fake)
    assert "Aktualisierung offen" in text
    assert 'Einzelne Sportarten' in text
    assert "erfolgreich geprüft" not in text
    assert "provider" not in text.casefold()
    assert "token=secret" not in text
    assert "league 999" not in text
    assert "riskobet_summary" in fake.containers


def test_empty_view_has_filter_and_message_but_no_empty_section_heading(monkeypatch):
    view = _view()
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    assert fake.segmented_controls == [
        ("Sport", SPORT_FILTERS, "Alle", "riskobet-sport-filter")
    ]
    assert not [item for item in fake.messages if item[0] == "subheader"]
    assert "kein passendes Risiko-Szenario" in _all_text(fake)


def test_summary_uses_singular_for_one_scenario_and_one_event(monkeypatch):
    view = _view(_bundle("single"))
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    assert "1 Szenario aus 1 Spiel · Stand:" in _all_text(fake)
    assert "1 Szenarien aus 1 Spielen" not in _all_text(fake)


def test_corrupt_view_shows_only_consumer_safe_error(monkeypatch):
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(
        ui,
        "load_riskobet_view",
        lambda _path=None: (_ for _ in ()).throw(
            ValueError("API-Football provider token super-secret")
        ),
    )

    ui.render_riskobet()

    text = _all_text(fake)
    assert "nicht sicher angezeigt" in text
    assert "API-Football" not in text
    assert "super-secret" not in text
    assert not fake.segmented_controls


def test_real_latest_integrity_error_is_caught_without_a_streamlit_trace(
    monkeypatch,
    tmp_path,
):
    latest = tmp_path / "riskobet_latest.json"
    latest.write_text('{"schema_version":1}\n', encoding="utf-8")
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)

    ui.render_riskobet(latest)

    assert "nicht sicher angezeigt" in _all_text(fake)
    assert len([item for item in fake.messages if item[0] == "error"]) == 1


@pytest.mark.parametrize("one_goal", [.65, .84])
def test_alternatives_share_a_cell_only_within_the_same_section(monkeypatch, one_goal):
    from riskobet_candidates import adapt_football_candidates
    from test_riskobet_candidates import football_pool
    pool = football_pool(two_goals=.42, one_goal=one_goal)
    for row in pool:
        row.kickoff = START.isoformat()
    bundle, = adapt_football_candidates(pool, modeled_at=MODELED)
    high, low = sorted(bundle.candidates, key=lambda c: -c.model_probability)
    view = _view((bundle.snapshot, low), (bundle.snapshot, high))
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)
    monkeypatch.setattr(ui, "st", fake)
    ui.render_riskobet(now=MODELED)
    rows = [ctx for html, _, ctx in fake.markdown_calls if 'data-key="' in html]
    if one_goal == .65:
        assert high.market_key == "underdog_team_over_0_5_90_minutes"
        assert _rendered_candidate_ids(fake) == [low.candidate_id, high.candidate_id]
        assert all(("container", "riskobet_featured_grid") in row for row in rows)
        assert ("container", "riskobet_risk_grid") in rows[0]
        assert ("container", "riskobet_basic_grid") in rows[1]
        assert all(not any(k == "expander" for k, _ in ctx) for ctx in rows)
        assert "football_selection_pair" not in _all_text(fake)
        return
    assert _rendered_candidate_ids(fake) == [high.candidate_id, low.candidate_id]
    assert not any(k == "expander" for k, _ in rows[0])
    drawer, = [key for label, opened, key in fake.expanders if label == "Weitere Tipps (1)" and not opened]
    assert ("expander", drawer) in rows[1]
    assert [v for k, v in rows[0] if k == "column"] == [v for k, v in rows[1] if k == "column"]
    assert "football_selection_pair" not in _all_text(fake)


@pytest.mark.parametrize("sport,market", [
    ("football", "underdog_team_over_0_5_90_minutes"),
    ("tennis", "plus_1_5_sets"),
    ("esports", "at_least_one_map"),
])
def test_simple_only_has_separate_section_without_risk_label(monkeypatch, sport, market):
    bundle = _bundle("basic", sport=sport, market_key=market, model_probability=.72)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: _view(bundle))
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)
    monkeypatch.setattr(ui, "st", fake)
    ui.render_riskobet(now=MODELED)
    assert _rendered_candidate_ids(fake) == [bundle[1].candidate_id]
    assert "## Basismärkte" in _all_text(fake)
    assert "1 Basismarkt aus 1 Spiel" in _all_text(fake)
    assert "## Risiko-Szenarien" not in _all_text(fake)
    assert 'aria-label="Risiko-Szenario' not in _all_text(fake)
    assert not any(k.startswith("riskobet_featured_card_") for k in fake.containers)


def test_arema_simple_goal_never_displaces_the_same_games_risk_card(monkeypatch):
    snapshot, risk = _bundle("arema", market_key="double_chance_90_minutes",
                             model_probability=.480466)
    risk = replace(risk, selection_key="home_or_draw",
                   settlement_contract="riskobet-settlement-v1:football:double_chance_90_minutes:home_or_draw")
    basic = replace(risk, market_key="underdog_team_over_0_5_90_minutes", selection_key="home",
                    settlement_contract="riskobet-settlement-v1:football:underdog_team_over_0_5_90_minutes:home",
                    market_label="Außenseiter erzielt mindestens ein Tor", selection_label="Arema über 0,5 Tore",
                    model_probability=.722824,
                    cons=("Ein Tor ist ein einfacher Markt und wird nur wegen des konkreten Modellfaktors gezeigt.",))
    view = _view((snapshot, basic), (snapshot, risk))
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)
    monkeypatch.setattr(ui, "st", fake)
    ui.render_riskobet(now=MODELED)
    assert _rendered_candidate_ids(fake) == [risk.candidate_id, basic.candidate_id]
    assert not any(label.startswith("Weitere Tipps") for label, *_ in fake.expanders)
    text = _all_text(fake)
    assert text.index("## Risiko-Szenarien") < text.index("## Basismärkte")
    assert "wegen des konkreten Modellfaktors" not in text
    assert "27,7 %" in text
    assert len(set(fake.containers)) == len(fake.containers)


def test_basic_and_risk_page_counts_are_independent(monkeypatch):
    risks = tuple(_bundle(f"risk-{i:02d}") for i in range(21))
    basic = tuple(_bundle(f"easy-{i:02d}", market_key="underdog_team_over_0_5_90_minutes")
                  for i in range(21))
    view = _view(*(risks + basic))
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)
    visited = []
    for a, b in ((1, 2), (2, 1)):
        fake = RecordingStreamlit(widget_values={"riskobet-page-risk-21": a, "riskobet-page-basic-21": b})
        monkeypatch.setattr(ui, "st", fake)
        ui.render_riskobet(now=MODELED)
        ids = _rendered_candidate_ids(fake)
        assert len(ids) == 21
        assert len(set(ids) & {c.candidate_id for _, c in risks}) == (20 if a == 1 else 1)
        assert "21 Risiko-Szenarien · 21 Basismärkte" in _all_text(fake)
        visited.extend(ids)
    assert len(set(visited)) == 42


def test_featured_grid_flat_rows_and_exact_stable_keys(monkeypatch):
    bundles = (
        _bundle("football", sport="football"),
        _bundle("tennis", sport="tennis"),
        _bundle("basketball", sport="basketball"),
        _bundle("esports", sport="esports"),
    )
    view = _view(*bundles)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)

    first = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", first)
    ui.render_riskobet(now=MODELED)
    second = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", second)
    ui.render_riskobet(now=MODELED)

    assert first.column_groups[0][0] == 2
    assert len(first.column_groups) == 2
    assert "riskobet_page" in first.containers
    assert "riskobet_filters" in first.containers
    assert "riskobet_featured_grid" in first.containers
    assert {
        "riskobet_featured_card_0",
        "riskobet_featured_card_1",
        "riskobet_featured_card_2",
        "riskobet_additional_row_0",
    }.issubset(first.containers)
    assert len(first.expanders) == len(bundles)
    assert len({key for _label, _expanded, key in first.expanders}) == len(bundles)
    assert first.expanders == second.expanders
    assert all(key for _label, _expanded, key in first.expanders)
    assert all(label == "Analyse anzeigen" for label, _expanded, _key in first.expanders)
    assert all(not expanded for _label, expanded, _key in first.expanders)
    assert first.popovers == []
    assert first.popovers == second.popovers
    price_containers = [
        key
        for key in first.containers
        if str(key).startswith("riskobet_price_action_")
    ]
    assert price_containers == []
    action_order = [
        kind for kind, _value in first.event_log if kind in {"expander", "popover"}
    ]
    assert action_order == ["expander"] * len(bundles)

    first_markup_position = next(
        index for index, event in enumerate(first.event_log) if event[0] == "markdown"
    )
    first_expander_position = next(
        index for index, event in enumerate(first.event_log) if event[0] == "expander"
    )
    assert first_markup_position < first_expander_position
    assert "internal-provider-secret" not in _all_text(first)
    assert "Formfaktor für football" in _all_text(first)
    assert _rendered_candidate_ids(first) == [
        candidate.candidate_id for candidate in view.candidates
    ]
    assert "## Risiko-Szenarien" in _all_text(first)
    assert "## Top-Szenarien" not in _all_text(first)
    assert "## Weitere Szenarien" not in _all_text(first)


def test_isolated_set_observations_do_not_create_an_analysis_drawer(monkeypatch):
    snapshot, candidate = _bundle("compact-context", sport="tennis")
    observation = replace(snapshot.factors[0], factor_key="tennis_workload_a_0",
                          role=FactorRole.DISPLAY_ONLY, summary="Spieler A: zuletzt drei Sätze beobachtet.")
    snapshot = replace(snapshot, factors=(observation,))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    ui._render_detail(candidate, snapshot)
    assert 'zuletzt drei Sätze beobachtet' not in _all_text(fake)
    assert not fake.expanders


def test_public_factor_details_hide_frozen_source_identities(monkeypatch):
    base, _candidate_value = _bundle("identity", sport="esports")
    identity_factors = tuple(
        FactorEvidence(
            factor_key=key,
            summary=summary,
            source="esports_shadow_predictions",
            observed_at=MODELED - timedelta(hours=1),
            imported_at=MODELED,
            fresh_until=START,
            role=FactorRole.DISPLAY_ONLY,
        )
        for key, summary in (
            ("esports_match_id:55", "Eingefrorene PandaScore-Match-ID: 55."),
            ("esports_team1_id:7", "Eingefrorene PandaScore-Team-ID: 7."),
        )
    )
    snapshot = EventModelSnapshot(
        event_key=base.event_key,
        sport=base.sport,
        competition=base.competition,
        event_label=base.event_label,
        starts_at=base.starts_at,
        modeled_at=base.modeled_at,
        input_cutoff_at=base.input_cutoff_at,
        model_version=base.model_version,
        input_hash=base.input_hash,
        factors=base.factors + identity_factors,
    )
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)

    ui._render_factor_details(snapshot)

    text = _all_text(fake)
    assert "Formfaktor für identity" in text
    assert "Quellzeile" not in text
    assert "PandaScore" not in text
    assert "Team-ID" not in text
    assert "Match-ID" not in text


def test_esports_form_is_visible_without_opening_analysis_and_not_duplicated(monkeypatch):
    snapshot, candidate = _bundle("recent-esports", sport="esports")
    form = replace(
        snapshot.factors[0],
        factor_key="esports_recent_form",
        summary="Letzte 5 Serien: Team A 2/5 Siege · Team B 4/5 Siege. Im Elo berücksichtigt.",
    )
    snapshot = replace(snapshot, factors=(form,))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)

    ui._render_detail(candidate, snapshot)

    mentions = [item for item in fake.messages if "Letzte 5 Serien:" in str(item[1])]
    assert len(mentions) == 1
    assert mentions[0][0] == "caption"
    assert not any(kind == "expander" for kind, _ in mentions[0][2])
    assert 'Im Elo berücksichtigt' not in _all_text(fake)
    assert 'Im Elo berücksichtigt' in snapshot.factors[0].summary


def test_full_ui_keeps_sport_facts_in_opened_details_and_method_notes_internal(monkeypatch):
    base, candidate = _bundle('sport-facts', sport='tennis')
    facts = (
        ('tennis_calibrated_match_model',
         'Kalibriertes Sieger-Modell plus Satzsimulation; Außenseiter 36,0 %.', FactorRole.MODEL),
        ('football_fixture_id:55',
         'Vollständige gemeinsame Marktverteilung; mindestens 12 Venue-Beobachtungen je Team.', FactorRole.MODEL),
        ('esports_subgraph_elo',
         'Subgraph-Elo 1600/1500, Best-of-3; abgeleitete Mapchance 35,0 %.', FactorRole.MODEL),
        ('prematch_model_0',
         'Erwartete Tore in regulärer Spielzeit: 2.10/1.80.', FactorRole.MODEL),
        ('prematch_model_1',
         'Aus den Punktedifferenzen geschätzte Streuung: 12.10 Punkte.', FactorRole.MODEL),
        ('prematch_model_2',
         'Gegnerbereinigte T20-Stärkedifferenz: 0.300; ausschließlich explizite Matchsieger.', FactorRole.MODEL),
        ('tennis_surface_evidence',
         'Hartplatz: Alpha 25 erfasste Spiele · Beta 21 erfasste Spiele', FactorRole.DISPLAY_ONLY),
        ('customer_recent_a',
         'Alpha: 4/5 Siege; Gegner Gamma 2:1.', FactorRole.DISPLAY_ONLY),
        ('customer_counter_'+candidate.selection_key,
         'Beta gewann beide Direktduelle.', FactorRole.DISPLAY_ONLY),
        ('tennis_workload_a_0',
         'Alpha: zuletzt drei Sätze gegen Gamma.', FactorRole.DISPLAY_ONLY),
        ('football_context_0_injuries',
         'Ausfälle: Heim A fällt aus; Gast B fraglich.', FactorRole.DISPLAY_ONLY),
        ('football_context_0_lineups',
         'Aufstellungen: required_missing', FactorRole.DISPLAY_ONLY),
    )
    factors = tuple(replace(base.factors[0], factor_key=key, summary=summary, role=role)
                    for key, summary, role in facts)
    snapshot = replace(base, factors=factors)
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id, context_state=ContextState.PARTIAL)
    view = _view((snapshot, candidate))
    before = deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)
    monkeypatch.setattr(ui, 'load_riskobet_view', lambda _path=None: view)

    ui.render_riskobet()

    # RecordingStreamlit enters collapsed expanders too, checking all emitted
    # detail text, not merely the initially visible card.
    text = _all_text(fake)
    for fact in ('Belag: Hartplatz', 'Alpha: 25 erfasste Spiele', 'Alpha: 4/5 Siege',
                 'Gegner Gamma 2:1', 'Gegenargument: Beta gewann beide Direktduelle.',
                 'Alpha: zuletzt drei Sätze gegen Gamma.',
                 'Ausfälle: Heim A fällt aus; Gast B fraglich.',
                 'Aufstellungen: noch nicht bestätigt',
                 'Erwartete Tore in regulärer Spielzeit: 2.10/1.80.',
                 'Kontext teilweise offen'):
        assert fact in text
    for technical in ('Modellstand:', 'Berechnet:', 'Sicherheitswert', 'Evidenzprüfung',
                      'Im Test · noch nicht historisch bestätigt',
                      'Beobachtet, noch nicht als Zu-/Abschlag eingerechnet',
                      'Kalibriertes Sieger-Modell', 'Satzsimulation', 'Marktverteilung',
                      'Venue-Beobachtungen', 'Subgraph-Elo', 'Mapchance', 'Streuung',
                      'Stärkedifferenz', 'required_missing'):
        assert technical not in text
    detail_rows = [row for row in fake.messages if row[0] == 'write']
    assert detail_rows
    assert all(any(kind == 'expander' for kind, _ in row[2]) for row in detail_rows)
    assert view == before
    assert candidate.cautious_probability == 0.30
    assert candidate.stage is EvidenceStage.SHADOW
    assert snapshot.factors == factors


def test_tennis_surface_evidence_is_visible_without_opening_analysis(monkeypatch):
    snapshot, candidate = _bundle("surface-tennis", sport="tennis")
    evidence = replace(
        snapshot.factors[0],
        factor_key="tennis_surface_evidence",
        role=FactorRole.DISPLAY_ONLY,
        summary="Hartplatz: A 1.611 Elo (25 Spiele) · B 1.489 Elo (21 Spiele) · Belag-Elo berücksichtigt",
    )
    snapshot = replace(snapshot, factors=(evidence,))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    ui._render_detail(candidate, snapshot)
    mentions = [
        item for item in fake.messages
        if "A: 25 erfasste Spiele" in str(item[1])
    ]
    assert len(mentions) == 1, fake.messages
    assert not any('Elo' in str(item[1]) for item in fake.messages)
    assert mentions[0][0] == "caption"
    assert not any(kind == "expander" for kind, _ in mentions[0][2])
    assert 'Belag: Hartplatz' in _all_text(fake)
    assert not fake.expanders


def test_legacy_tennis_form_is_per_player_and_generic_observations_have_no_empty_drawer(monkeypatch):
    snapshot, candidate = _bundle('legacy-compact', sport='tennis')
    form = ('Arthur Gea: 3/5 · 6/10 Siege (Hartplatz · letzte 5 / 10 erfasste Spiele · '
            '22.08.2026–28.09.2026 · K.-o.-Runden einschließlich Qualifikation). '
            'Zhang Zhizhen: 2/5 · 4/10 Siege (Hartplatz · letzte 5 / 10 erfasste Spiele · '
            '22.08.2026–28.09.2026 · K.-o.-Runden einschließlich Qualifikation).')
    recovery = ('Arthur Gea: jüngstes beobachtetes Ergebnis seit 10.0 Stunden bestätigt; '
                'unvollständige Historie belegt keine tatsächliche Erholungsdauer.')
    simulation = 'Die Serve-Simulation weist 64.2% für drei Sätze aus.'
    factor_values = (
        ('tennis_calibrated_match_model', simulation, FactorRole.MODEL),
        ('tennis_surface_evidence', form, FactorRole.DISPLAY_ONLY),
        ('tennis_workload_a_0', recovery, FactorRole.DISPLAY_ONLY),
    )
    factors = tuple(replace(snapshot.factors[0], factor_key=key, summary=value, role=role)
                    for key, value, role in factor_values)
    snapshot = replace(snapshot, factors=factors)
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id,
        pros=(simulation,), cons=(recovery,))
    view = _view((snapshot, candidate))
    before = deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)
    monkeypatch.setattr(ui, 'load_riskobet_view', lambda _path=None: view)

    ui.render_riskobet()

    captions = [value for kind, value, _ in fake.messages if kind == 'caption']
    assert captions.count('Belag: Hartplatz') == 1
    assert captions.count('Arthur Gea: 3/5 Siege · 6/10 Siege') == 1
    assert captions.count('Zhang Zhizhen: 2/5 Siege · 4/10 Siege') == 1
    text = _all_text(fake)
    for internal in (form, recovery, simulation, '22.08.2026', 'K.-o.-Runden',
                     'Keine weiteren Spielinformationen', 'Erholungsdauer', 'Serve-Simulation'):
        assert internal not in text
    assert not fake.expanders
    assert view == before
    assert candidate.pros == (simulation,) and candidate.cons == (recovery,)
    assert snapshot.factors == factors


def test_exact_user_reported_card_has_two_compact_records_and_no_empty_analysis(monkeypatch):
    bundle = _legacy_tsitsipas_etcheverry_bundle()
    view = _view(bundle)
    before = deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)
    monkeypatch.setattr(ui, 'load_riskobet_view', lambda _path=None: view)

    ui.render_riskobet()

    captions = [value for kind, value, _ in fake.messages if kind == 'caption']
    assert captions.count('Belag: Hartplatz') == 1
    assert captions.count('Stefanos Tsitsipas: 3/5 Siege · 6/10 Siege') == 1
    assert captions.count('Tomas Martin Etcheverry: 3/5 Siege · 4/10 Siege') == 1
    text = _all_text(fake)
    assert '50.0 %' in text and 'Über 2,5 Sätze' in text
    for protocol in ('Serve-Simulation', 'Best-of-3-Match', 'Erholungsdauer',
                     'beobachtete Sätze', '02.08.2026', '18.03.2026',
                     'K.-o.-Runden', 'Keine weiteren Spielinformationen'):
        assert protocol not in text
    assert not fake.expanders
    assert view == before


def test_compact_tennis_keeps_concrete_context_and_existing_results_in_nonempty_details(monkeypatch):
    snapshot, candidate = _bundle('compact-result-details', sport='tennis')
    values = (
        ('tennis_calibrated_match_model', 'Kalibriertes Sieger-Modell plus Satzsimulation.', FactorRole.MODEL),
        ('customer_recent_a', 'Arthur: 3/5 Siege; Gegner Gamma 2:1.', FactorRole.DISPLAY_ONLY),
        ('customer_counter_'+candidate.selection_key, 'Zhang gewann beide Direktduelle.', FactorRole.DISPLAY_ONLY),
        ('football_context_0_injuries', 'Ausfälle: Heim A fällt aus; Gast B fraglich.', FactorRole.DISPLAY_ONLY),
        ('football_context_0_weather', 'Wetter: 12 °C, leichter Regen.', FactorRole.DISPLAY_ONLY),
        ('tennis_workload_a_0', 'Arthur: vorheriges Match endete mit Aufgabe; verletzter Spieler und Ursache nicht belegt.', FactorRole.DISPLAY_ONLY),
    )
    snapshot = replace(snapshot, factors=tuple(replace(snapshot.factors[0], factor_key=key, summary=text, role=role)
                                             for key, text, role in values))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id)
    before = deepcopy(snapshot), deepcopy(candidate)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)

    ui._render_detail(candidate, snapshot)

    assert len(fake.expanders) == 1
    text = _all_text(fake)
    for actual in ('Gegner Gamma 2:1', 'Gegenargument: Zhang gewann beide Direktduelle.',
                   'Heim A fällt aus', 'Gast B fraglich', '12 °C, leichter Regen',
                   'vorheriges Match endete mit Aufgabe', 'Ursache nicht belegt'):
        assert actual in text
    assert 'Keine weiteren Spielinformationen' not in text
    assert 'Arthur ist verletzt' not in text and 'Arthur ist müde' not in text
    assert (snapshot, candidate) == before


def test_native_compact_form_captions_keep_long_and_html_player_names_as_data(monkeypatch):
    snapshot, candidate = _bundle('compact-xss', sport='tennis')
    name = 'J. <script>alert(1)</script> ' + 'LongName'*10
    text = (name + ': 3/5 · 6/10 Siege (Hartplatz · letzte 5 / 10 erfasste Spiele · '
            '22.08.2026–28.09.2026). Open: 2/5 · 4/10 Siege '
            '(Hartplatz · letzte 5 / 10 erfasste Spiele · 22.08.2026–28.09.2026).')
    factor = replace(snapshot.factors[0], factor_key='tennis_surface_evidence', role=FactorRole.DISPLAY_ONLY, summary=text)
    snapshot = replace(snapshot, factors=(factor,))
    candidate = replace(candidate, snapshot_id=snapshot.snapshot_id)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, 'st', fake)

    ui._render_detail(candidate, snapshot)

    # Native Streamlit captions use its safe Markdown path, never raw HTML.
    captions = [value for kind, value, _ in fake.messages if kind == 'caption']
    assert name + ': 3/5 Siege · 6/10 Siege' in captions
    assert 'Open: 2/5 Siege · 4/10 Siege' in captions  # No machine-status name rewrite.
    assert not fake.markdown_calls
    assert not fake.expanders


def test_production_like_payload_hides_internal_stage_and_factor_status(
    monkeypatch,
):
    base_snapshot, base_candidate = _bundle("production-context")
    raw_factor = FactorEvidence(
        factor_key="football_context_0_weather",
        summary="Wetter: passed",
        source="api-football-context",
        observed_at=MODELED - timedelta(minutes=20),
        imported_at=MODELED,
        fresh_until=START,
        role=FactorRole.MODEL,
    )
    snapshot = replace(base_snapshot, factors=(raw_factor,))
    candidate = replace(
        base_candidate,
        snapshot_id=snapshot.snapshot_id,
        pros=("Wetter: passed",),
        cons=("Aufstellungen: required_missing",),
    )
    payload = _payload((snapshot, candidate))
    monkeypatch.setattr(ui.RiskBetStore, "read_latest", lambda _self: payload)
    view = ui.load_riskobet_view()
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    text = _all_text(fake)
    assert "Im Test · noch nicht historisch bestätigt" not in text
    assert "Sicherheitswert" not in text
    assert "Heuristischer Abschlag" not in text
    assert "Wetter: geprüft" in text
    assert "Aufstellungen: noch nicht bestätigt" in text
    for internal in ("Shadow", "passed", "required_missing"):
        assert internal not in text


def test_manual_quotes_above_floor_do_not_change_visibility_or_model_order(monkeypatch):
    bundles = (
        _bundle("football-one", sport="football"),
        _bundle("football-two", sport="football"),
        _bundle("tennis-one", sport="tennis"),
        _bundle("basketball-one", sport="basketball"),
    )
    view = _view(*bundles)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    plain = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", plain)
    ui.render_riskobet()

    quote_state = {}
    for index, candidate in enumerate(view.candidates):
        quote_state[
            f"riskobet-quote-{ui._widget_suffix(candidate)}"
        ] = (1.20, 25.0, 2.0, 8.0)[index]
    repriced = RecordingStreamlit(session_state=quote_state)
    monkeypatch.setattr(ui, "st", repriced)
    ui.render_riskobet()

    assert _rendered_candidate_ids(plain) == _rendered_candidate_ids(repriced)
    assert len(_rendered_candidate_ids(repriced)) == len(bundles)
    assert "Quote beobachtet" not in _all_text(repriced)


def test_actual_riskobet_page_ignores_old_time_state_and_ranks_model_chance(monkeypatch):
    early = _bundle('early-model', model_probability=.36)
    late_snapshot, late_candidate = _bundle('late-model', model_probability=.70)
    late_snapshot = replace(late_snapshot, starts_at=START+timedelta(hours=1))
    late_candidate = replace(late_candidate, snapshot_id=late_snapshot.snapshot_id,
                             starts_at=late_snapshot.starts_at)
    view = _view(early, (late_snapshot, late_candidate))
    before = deepcopy(view)
    fake = RecordingStreamlit(session_state={'riskobet_order': 'Startzeit'},
                             widget_values={'riskobet_order': 'Startzeit'})
    monkeypatch.setattr(ui, 'st', fake)
    monkeypatch.setattr(ui, 'load_riskobet_view', lambda _path=None: view)
    ui.render_riskobet(now=MODELED)
    assert _rendered_candidate_ids(fake) == [early[1].candidate_id, late_candidate.candidate_id]
    assert view == before


@pytest.mark.parametrize(
    ("probability", "stage", "expected"),
    (
        (0.36, EvidenceStage.SHADOW, "Implizite Quotechance: 25.0 %"),
        (None, EvidenceStage.RESEARCH, "Modellchance noch offen"),
    ),
)
def test_manual_quote_state_is_ignored_by_model_only_riskobet(
    monkeypatch,
    probability,
    stage,
    expected,
):
    bundle = _bundle(
        "quote",
        stage=stage,
        model_probability=probability,
        cautious_probability=None if probability is None else 0.30,
    )
    view = _view(bundle)
    candidate = view.candidates[0]
    quote_key = f"riskobet-quote-{ui._widget_suffix(candidate)}"
    fake = RecordingStreamlit(session_state={quote_key: "4,00"})
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    text = _all_text(fake)
    assert expected not in text
    assert "Mindestquote" not in text
    assert "gesperrt" not in text.casefold()
    assert "Quote beobachtet" not in text
    assert "4.00" not in text


def test_filter_options_are_exact_and_filtering_does_not_load_again(monkeypatch):
    view = _view(
        _bundle("football-filter", sport="football"),
        _bundle("tennis-filter", sport="tennis"),
    )
    calls = []
    fake = RecordingStreamlit(
        widget_values={"riskobet-sport-filter": "Tennis"}
    )
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(
        ui,
        "load_riskobet_view",
        lambda _path=None: calls.append("read") or view,
    )

    ui.render_riskobet()

    assert calls == ["read"]
    assert fake.segmented_controls[0][1] == SPORT_FILTERS
    markup = "\n".join(item[0] for item in fake.markdown_calls)
    assert "Außenseiter tennis-filter" in markup
    assert "Außenseiter football-filter" not in markup


@pytest.mark.parametrize("sport", ("football", "tennis", "basketball", "ice_hockey", "cricket", "esports"))
@pytest.mark.parametrize("elapsed", (timedelta(0), timedelta(microseconds=1), timedelta(days=1)))
def test_started_scenarios_are_not_upcoming_proposals_for_any_sport(monkeypatch, sport, elapsed):
    view = _view(_bundle("started-" + sport, sport=sport))
    before = deepcopy(view)
    fake = RecordingStreamlit()
    overlay_reads = []
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", lambda *args: overlay_reads.append(args) or {})

    ui.render_riskobet(now=START + elapsed)

    assert not _rendered_candidate_ids(fake)
    assert "kein passendes Risiko-Szenario" in _all_text(fake)
    assert "## Szenarien nach Datenqualität" not in _all_text(fake)
    assert "## Weitere Szenarien" not in _all_text(fake)
    assert overlay_reads == []
    assert view == before


def test_upcoming_projection_uses_exact_aware_start_and_preserves_order_and_evidence():
    from zoneinfo import ZoneInfo

    bundles = (_bundle("future-1"), _bundle("future-2", sport="tennis"))
    view = _view(*bundles)
    before = deepcopy(view)
    # Compare instants, not Zurich/UTC clock labels; include the last microsecond.
    zurich_now = (START - timedelta(microseconds=1)).astimezone(ZoneInfo("Europe/Zurich"))
    assert ui.upcoming_riskobet_candidates(view, now=zurich_now) == view.candidates
    assert ui.upcoming_riskobet_candidates(view, now=START) == ()
    assert ui.upcoming_riskobet_candidates(view, now=START.astimezone(ZoneInfo("America/New_York"))) == ()
    assert view == before
    assert all(candidate is original for candidate, original in zip(
        ui.upcoming_riskobet_candidates(view, now=MODELED), view.candidates))


def test_default_render_clock_filters_started_match_without_user_refreshing_data(monkeypatch):
    class AtStartClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(START.timestamp(), tz)

    view = _view(_bundle("default-clock"))
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "datetime", AtStartClock)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet()

    assert not _rendered_candidate_ids(fake)
    assert "kein passendes Risiko-Szenario" in _all_text(fake)


def test_upcoming_projection_handles_repeated_dst_clock_hour_as_two_instants():
    from zoneinfo import ZoneInfo

    snapshot, candidate = _bundle("zurich-dst")
    start = datetime(2030, 10, 27, 1, 30, tzinfo=timezone.utc)
    snapshot = replace(snapshot, starts_at=start)
    candidate = replace(candidate, starts_at=start, snapshot_id=snapshot.snapshot_id)
    view = _view((snapshot, candidate))
    first_two_thirty = datetime(2030, 10, 27, 2, 30, tzinfo=ZoneInfo("Europe/Zurich"), fold=0)
    second_two_thirty = datetime(2030, 10, 27, 2, 30, tzinfo=ZoneInfo("Europe/Zurich"), fold=1)

    assert ui.upcoming_riskobet_candidates(view, now=first_two_thirty) == (candidate,)
    assert ui.upcoming_riskobet_candidates(view, now=second_two_thirty) == ()


@pytest.mark.parametrize("bad_now", (datetime(2030, 1, 2, 18), "2030-01-02T18:00:00Z", False))
def test_upcoming_projection_rejects_ambiguous_comparison_clock(bad_now):
    with pytest.raises(ui.RiskBetViewError, match="timezone-aware"):
        ui.upcoming_riskobet_candidates(_view(_bundle("bad-clock")), now=bad_now)


@pytest.mark.parametrize("bad_start", (None, "", "not-a-time", "2030-01-02T18:00:00", 1893616800))
def test_missing_or_invalid_starts_are_not_silently_rendered_as_upcoming(monkeypatch, bad_start):
    payload = _payload(_bundle("bad-start"))
    payload["snapshots"][0]["starts_at"] = bad_start
    payload["candidates"][0]["starts_at"] = bad_start
    monkeypatch.setattr(ui, "_read_latest", lambda _path=None: payload)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)

    ui.render_riskobet(now=MODELED)

    assert not _rendered_candidate_ids(fake)
    assert "nicht sicher angezeigt" in _all_text(fake)


def test_future_revision_of_rescheduled_event_remains_visible_without_rewriting_old_snapshot(monkeypatch):
    old_snapshot, old_candidate = _bundle("rescheduled")
    revised_snapshot = replace(old_snapshot, starts_at=START + timedelta(hours=2),
        input_hash=hashlib.sha256(b"new-native-schedule-input").hexdigest())
    revised_candidate = replace(old_candidate, snapshot_id=revised_snapshot.snapshot_id,
        starts_at=revised_snapshot.starts_at)
    payload = _payload((old_snapshot, old_candidate), (revised_snapshot, revised_candidate))
    # Latest publishes one revision per stable candidate identity, while its
    # retained snapshots can still include the immutable previous schedule.
    payload["candidates"] = payload["candidates"][1:]
    monkeypatch.setattr(ui, "_read_latest", lambda _path=None: payload)
    view = ui.load_riskobet_view()
    before = deepcopy(payload), deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)

    ui.render_riskobet(now=START + timedelta(minutes=30))

    assert _rendered_candidate_ids(fake) == [revised_candidate.candidate_id]
    assert "02.01. 21:00" in _all_text(fake)
    assert len(view.candidates) == 1
    assert view.snapshots[old_snapshot.snapshot_id] == old_snapshot
    assert ui.upcoming_riskobet_candidates(_view((old_snapshot, old_candidate)),
        now=START + timedelta(minutes=30)) == ()
    assert (payload, view) == before


def test_future_start_does_not_infer_a_fresh_context_or_reset_old_model_times(monkeypatch):
    snapshot, candidate = _bundle("stale-context")
    candidate = replace(candidate, context_state=ContextState.STALE)
    view = _view((snapshot, candidate))
    before = deepcopy(view)
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)

    ui.render_riskobet(now=START - timedelta(minutes=1))

    assert _rendered_candidate_ids(fake) == [candidate.candidate_id]
    assert "Kontext veraltet" in _all_text(fake)
    assert "Kontext frisch" not in _all_text(fake)
    assert view == before


def test_started_scenarios_do_not_take_event_cap_featured_or_pagination_slots(monkeypatch):
    started = _bundle("elapsed")
    snapshot, candidate = _bundle("next")
    snapshot = replace(snapshot, starts_at=START + timedelta(hours=1))
    candidate = replace(candidate, starts_at=snapshot.starts_at, snapshot_id=snapshot.snapshot_id)
    view = _view(started, (snapshot, candidate))
    fake = RecordingStreamlit()
    monkeypatch.setattr(ui, "st", fake)
    monkeypatch.setattr(ui, "load_riskobet_view", lambda _path=None: view)
    monkeypatch.setattr(ui, "load_shared_price_overlays", _checked_price_overlays)

    ui.render_riskobet(now=START)

    assert _rendered_candidate_ids(fake) == [candidate.candidate_id]
    assert "1 Szenario aus 1 Spiel" in _all_text(fake)
    assert "riskobet_additional" not in fake.containers
