import pytest

import live_market_comparison as comparison
from live_tip_ledger import live_only_comparison_policy
from tests.test_live_recent_phase_comparison import _snapshot, _window


def test_scope_accepts_only_typed_events_and_league():
    state = {"league": {"id": 39}, "events": [], "fixture": {"status": {}}}
    assert comparison.anchor_scope(state)
    assert not comparison.anchor_scope(state | {"league": "39"})
    assert not comparison.anchor_scope(state | {"events": [None]})


def test_live_league_no_false_quiet_opening_or_research_fallback():
    current = _snapshot((.07, .04), minute=20, phase="1H")
    window = _window((0., 0.), minute=20, duration=5)
    assert comparison.compare_recent_phase_markets(current, window)[0].has_clear_lift
    new = comparison.compare_public_anchor(current, window, league=39)
    assert not any(p.has_clear_lift for p in new)
    assert comparison.compare_public_anchor(current, window, league=None) is None
    assert comparison.compare_public_anchor(current, {}, league=39) is None
    assert comparison.compare_public_anchor(current, window, league=True) is None
    assert comparison.compare_public_anchor(current, window, league=999999) is None


def test_anchor_matches_pretested_law_only_for_eligible_games():
    current = _snapshot((1.3, .37))
    window = _window((.98, .02), duration=5)
    new = comparison.compare_public_anchor(current, window, league=3)
    tested = comparison.compare_anchored_phase_markets(current, window, league=3)
    assert new and new == [p for p in tested if .55 <= p.probability < 1 and p.lift > 1e-12]
    assert comparison.compare_public_anchor(_snapshot((1.3, .37), red=1), window, league=3) is None
    assert live_only_comparison_policy(comparison.LIVE_ANCHOR_MODEL_VERSION).endswith("v4")
    with pytest.raises(ValueError):
        live_only_comparison_policy(comparison.LIVE_ANCHOR_MODEL_VERSION + "-typo")
