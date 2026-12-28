"""Open regulation-time goal markets on two paired, price-independent rest-of-game laws."""

from dataclasses import dataclass
from itertools import accumulate
import math

from redcard_events import period_clock, score_pair


MIN_PUBLIC_LIVE_MINUTE = 15
MIN_PUBLIC_LIVE_LIFT = 0.05
LIVE_ONLY_MODEL_VERSION = "live-restspiel-xg-neutral-split-v1"
LIVE_PRESSURE_MODEL_VERSION = "live-restspiel-recent-pressure-v2"
LIVE_PHASE_MODEL_VERSION = "live-restspiel-recent-phase-v3"
LIVE_ANCHOR_MODEL_VERSION = "live-restspiel-league-phase-v4"
LIVE_ONLY_MODEL_VERSIONS = frozenset({LIVE_ONLY_MODEL_VERSION, LIVE_PRESSURE_MODEL_VERSION})
_LIVE_ONLY_PSEUDO_MINUTES = 30


@dataclass(frozen=True)
class LiveMarketPick:
    market: str
    side: str
    label: str
    probability: float
    reference: float

    @property
    def lift(self):
        return self.probability - self.reference

    @property
    def has_clear_lift(self):
        return self.lift >= MIN_PUBLIC_LIVE_LIFT - 8 * math.ulp(1.0)


@dataclass(frozen=True)
class _Event:
    """Inclusive integer interval on the final count or goal margin; None means unbounded."""

    axis: str
    low: int | None = None
    high: int | None = None
    invert: bool = False

    def contains(self, value):
        inside = (self.low is None or value >= self.low) and (self.high is None or value <= self.high)
        return not inside if self.invert else inside


_MARKETS = {
    "ft_result": "Spielausgang",
    "ft_dc": "Doppelte Chance",
    "ft_handicap": "Handicap",
    "ft_total": "Gesamttore",
    "ft_team_total": "Teamtore",
    "ft_multigoal": "Torbereich",
    "next_goal": "Noch ein Tor",
    "team_scores": "Team trifft noch",
    "btts": "BTTS",
    "ft_btts": "BTTS",
    "next_scorer": "Nächstes Tor",
}


def _catalog():
    # A single outcome definition drives display, probability, open status and final settlement.
    e = _Event
    rows = {
        ("ft_result", "home"): (e("margin", 1), "Sieg {home}"),
        ("ft_result", "draw"): (e("margin", 0, 0), "Unentschieden"),
        ("ft_result", "away"): (e("margin", high=-1), "Sieg {away}"),
        ("ft_dc", "1x"): (e("margin", 0), "{home} oder Unentschieden"),
        ("ft_dc", "x2"): (e("margin", high=0), "{away} oder Unentschieden"),
        ("ft_dc", "12"): (e("margin", 0, 0, True), "Kein Unentschieden"),
        ("btts", "yes"): (e("btts", 1), "Beide Teams treffen"),
        # A pre-comparison settlement worker interpreted all `btts` rows as YES.
        ("ft_btts", "no"): (e("btts", 1, invert=True), "Mindestens ein Team bleibt ohne Tor"),
        ("next_goal", "any"): (e("remaining_total", 1), "Mindestens 1 weiteres Tor"),
        ("team_scores", "home"): (e("remaining_home", 1), "{home} trifft noch"),
        ("team_scores", "away"): (e("remaining_away", 1), "{away} trifft noch"),
        ("next_scorer", "home"): (e("next_home"), "Nächstes Tor: {home}"),
        ("next_scorer", "away"): (e("next_away"), "Nächstes Tor: {away}"),
        ("next_scorer", "none"): (e("remaining_total", 0, 0), "Kein weiteres Tor"),
    }
    for axis in ("total", "home", "away"):
        group = "ft_total" if axis == "total" else "ft_team_total"
        prefix = "" if axis == "total" else axis + "_"
        for n in range(5 if axis == "total" else 3):
            for direction, label, event in (("over", "Über", e(axis, n + 1)), ("under", "Unter", e(axis, high=n))):
                text = (
                    f"{label} {n},5 Tore im Spiel"
                    if axis == "total"
                    else "{" + axis + "}: " + f"{label} {n},5 Tore"
                )
                rows[group, f"{prefix}{direction}_{n}_5"] = event, text
        bounds = ((1, 3), (1, 4), (2, 4), (2, 3)) if axis == "total" else ((1, 3), (1, 4), (2, 4))
        for lo, hi in bounds:
            text = f"{lo}–{hi} Tore im Spiel" if axis == "total" else "{" + axis + "}: " + f"{lo}–{hi} Tore"
            rows["ft_multigoal", f"{axis}_{lo}_{hi}"] = e(axis, lo, hi), text
    for team in ("home", "away"):
        for n in (0, 1):
            for sign, symbol in (("minus", "−"), ("plus", "+")):
                # home + handicap > away, or equivalently margin below the mirrored away cut.
                cut = n + 1 if sign == "minus" else -n
                event = e("margin", cut) if team == "home" else e("margin", high=-cut)
                rows["ft_handicap", f"{team}_{sign}_{n}_5"] = event, "{" + team + "} Handicap " + f"{symbol}{n},5"
    return rows


_CATALOG = _catalog()
_SIDES = {key: tuple(side for market, side in _CATALOG if market == key) for key in _MARKETS}
_RELATIVE = {"next_goal", "team_scores", "next_scorer"}
_CANONICAL = {}
for _key, (_event, _) in _CATALOG.items():
    _CANONICAL.setdefault(_event, _key)


def catalog_sides():
    return dict(_SIDES)


def display_market(market):
    return _MARKETS.get(market, "") if isinstance(market, str) else ""


def _entry(market, side):
    return _CATALOG.get((market, side)) if isinstance(market, str) and isinstance(side, str) else None


def canonical_live_market(market, side):
    """Keep the first label for the same settlement event, e.g. win over −0.5."""
    entry = _entry(market, side)
    return _CANONICAL[entry[0]] if entry is not None else None


def selection_labels(market, side, home_name, away_name):
    entry = _entry(market, side)
    if (
        not entry
        or not all(isinstance(n, str) and n.strip() for n in (home_name, away_name))
        or home_name.strip().casefold() == away_name.strip().casefold()
    ):
        return None
    return _MARKETS[market], entry[1].format(home=home_name, away=away_name)


def _axis_value(axis, home, away):
    return {
        "margin": home - away,
        "total": home + away,
        "home": home,
        "away": away,
        "btts": int(min(home, away) > 0),
    }[axis]


def market_open(market, side, home, away):
    entry = _entry(market, side)
    if not entry or score_pair({"home": home, "away": away}) is None:
        return False
    event = entry[0]
    if market in _RELATIVE or event.axis == "margin":
        return True
    value = _axis_value(event.axis, home, away)
    if event.axis == "btts":
        return value == 0
    return (event.high is None and value < event.low) or (event.high is not None and value <= event.high)


def final_verdict(market, side, home, away):
    """Relative/event-order markets cannot be settled from a final score."""
    entry = _entry(market, side)
    if not entry or market in _RELATIVE or score_pair({"home": home, "away": away}) is None:
        return None
    event = entry[0]
    return event.contains(_axis_value(event.axis, home, away))


def _poisson_mass(rate):
    """Marginal only; bound the omitted tail by its decreasing geometric envelope."""
    value = math.exp(-rate)
    mass = [value]
    while True:
        index = len(mass)
        next_value = value * rate / index
        ratio = rate / (index + 1)
        if ratio < 1 and next_value <= 1e-16 * (1 - ratio):
            return mass
        mass.append(next_value)
        value = next_value


class _Law:
    """One pair of independent residual Poisson rates; no per-market score matrices."""

    def __init__(self, rates, scores):
        h, a = rates
        self.rates = {"home": h, "away": a, "total": h + a}
        self.scores = {"home": scores[0], "away": scores[1], "total": sum(scores)}
        self.margin = scores[0] - scores[1]
        self.away_mass = _poisson_mass(a)
        self.home_cdf = list(accumulate(_poisson_mass(h)))
        self.cdfs = {}

    def cdf(self, axis, bound):
        if (axis, bound) in self.cdfs:
            return self.cdfs[axis, bound]
        if axis == "margin":
            # Given j further away goals, D <= k iff i <= k - (score_H-score_A) + j.
            cut = bound - self.margin
            value = math.fsum(
                p * self.home_cdf[min(cut + j, len(self.home_cdf) - 1)]
                for j, p in enumerate(self.away_mass)
                if cut + j >= 0
            )
        else:
            team = axis.removeprefix("remaining_")
            k = bound - (0 if axis.startswith("remaining_") else self.scores[team])
            rate = self.rates[team]
            value = 0.0 if k < 0 else math.exp(-rate) * sum(rate**i / math.factorial(i) for i in range(k + 1))
        self.cdfs[axis, bound] = min(1.0, max(0.0, value))  # floating-point summation only
        return self.cdfs[axis, bound]

    def probability(self, event):
        if event.axis == "btts":
            # If one team has scored, these are the same events as the other team's
            # over/under 0.5. A double complement would move an identical pick by an ULP.
            if self.scores["home"] or self.scores["away"]:
                team = "away" if self.scores["home"] else "home"
                no_goal = self.cdf(team, 0)
                return no_goal if event.invert else 1.0 - no_goal
            p = (1.0 - self.cdf("home", 0)) * (1.0 - self.cdf("away", 0))
        elif event.axis in ("next_home", "next_away"):
            rate = self.rates["total"]
            p = (1.0 - self.cdf("remaining_total", 0)) * (self.rates[event.axis[5:]] / rate) if rate else 0.0
        else:
            upper = 1.0 if event.high is None else self.cdf(event.axis, event.high)
            lower = 0.0 if event.low is None else self.cdf(event.axis, event.low - 1)
            p = upper - lower
        return 1.0 - p if event.invert else p


def _numbers(values, limit):
    return all(type(v) in (int, float) and 0 <= v <= limit for v in values)


def _pressure_observations(window, minute, extra, observed):
    if not isinstance(window, dict) or type(window.get("minutes")) is not int:
        return None
    duration = window["minutes"]
    earlier, earlier_extra = window.get("from_minute"), window.get("from_extra")
    if (not 5 <= duration <= 10 or type(earlier) is not int or type(earlier_extra) is not int
            or earlier_extra != 0 or window.get("to_minute") != minute
            or window.get("to_extra") != (extra or 0) or (extra or 0) != 0
            or minute - earlier != duration):
        return None
    xg = _pressure_deltas(window, observed)
    return (duration, xg) if xg is not None else None


def _phase_observations(window, period, clock, observed):
    if period not in {"1H", "2H"} or type(window.get("minutes")) is not int:
        return None
    duration = window["minutes"]
    start = period_clock(period, window.get("from_minute"), window.get("from_extra"))
    end = period_clock(period, window.get("to_minute"), window.get("to_extra"))
    if not 5 <= duration <= 10 or start is None or end != clock:
        return None
    # Both the packed (48') and split (45+3') clocks describe 48 minutes
    # of elapsed play, without promising additional minutes before half-time.
    earlier = sum(start[1:])
    if earlier <= 0 or sum(end[1:]) - earlier != duration:
        return None
    xg = _pressure_deltas(window, observed, recent_phase=True)
    return (earlier, duration, xg) if xg is not None else None


def _pressure_deltas(window, observed, *, recent_phase=False):
    deltas = window.get("deltas")
    if not isinstance(deltas, dict):
        return None
    xg, attempts, on_goal, corners = (deltas.get(k) for k in ("xg", "shots", "on_target", "corners"))
    if (any(not isinstance(pair, (tuple, list)) or len(pair) != 2
            for pair in (xg, attempts, on_goal, corners)) or not _numbers(xg, 20)):
        return None
    for dx, total, shots, target, corner in zip(xg, observed, attempts, on_goal, corners, strict=True):
        if (not all(type(x) is int and 0 <= x <= 99 for x in (shots, target, corner))
                or target > shots or dx > total
                or (dx > 0 and not (shots and (target or shots >= 2 or corner)))
                or (dx == 0 and (target if recent_phase else shots or corner))):
            return None
    # A corner or zero-xG blocked attempt is compatible with a quiet side;
    # V3 admits the observation, but neither counter adds to its xG.
    return xg


def compare_live_markets(ordinary):
    """None = unsupported snapshot, [] = checked and no open market with positive lift."""
    return _compare_live_markets(ordinary, study=False)


def compare_recent_phase_markets(ordinary, window):
    """Public v3: compare the latest verified same-regime interval with earlier play.

    The caller must supply a window from the native detail chain's recent_pressure
    validation. A legacy snapshot without the interval never becomes a v3 tip.
    """
    if (not isinstance(ordinary, dict) or ordinary.get("model_version") != LIVE_ONLY_MODEL_VERSION
            or not isinstance(window, dict)):
        return None
    return _compare_live_markets(ordinary, study=False, phase_window=window)


def paired_live_market_probabilities(ordinary, window):
    """Same state and open catalogue, including markets that neither model would publish."""
    if not isinstance(ordinary, dict) or ordinary.get("model_version") != LIVE_ONLY_MODEL_VERSION:
        return ()
    baseline = _compare_live_markets(ordinary, study=True)
    recent = _compare_live_markets(dict(ordinary, model_version=LIVE_PRESSURE_MODEL_VERSION,
                                       recent_pressure=window), study=True)
    if not baseline or not recent:
        return ()
    base = {(item.market, item.side): item.probability for item in baseline}
    probe = {(item.market, item.side): item.probability for item in recent}
    if base.keys() != probe.keys():
        return ()
    return tuple((market, side, base[market, side], probe[market, side]) for market, side in sorted(base))


def anchor_scope(fixture):
    """Predefined cohort covered by the replay, independent of model outputs."""
    from live_phase_anchor import COUNTS
    if (not isinstance(fixture, dict) or not isinstance(fixture.get("league"), dict)
            or not isinstance(fixture.get("fixture"), dict)
            or not isinstance(fixture["fixture"].get("status"), dict)):
        return False
    league = fixture["league"].get("id")
    status = fixture["fixture"]["status"]
    if (type(league) is not int or league not in COUNTS or status.get("extra") not in (None, 0)
            or not isinstance(fixture.get("events"), list)):
        return False
    return not any(not isinstance(e, dict) or str(e.get("detail", "")).strip().casefold() in
                   {"own goal", "red card", "second yellow card"}
                   for e in fixture["events"])


def compare_public_anchor(ordinary, window, *, league):
    """V4 is V3 with the frozen pre-November scoring and added-time prior."""
    from live_phase_anchor import COUNTS, profile
    if (type(league) is not int or league not in COUNTS or not isinstance(window, dict)
            or not isinstance(ordinary, dict) or ordinary.get("model_version") != LIVE_ONLY_MODEL_VERSION
            or not isinstance(ordinary.get("red_cards"), dict)
            or ordinary["red_cards"].get("status") != "VERIFIED_NONE"):
        return None
    return _compare_live_markets(ordinary, study=False, phase_window=window, anchor=profile(league))


def compare_anchored_phase_markets(ordinary, window, *, league):
    """Paired research only: all open markets, including the other side."""
    from live_phase_anchor import COUNTS, profile

    if (type(league) is not int or league not in COUNTS or not isinstance(window, dict)
            or not isinstance(ordinary, dict) or ordinary.get("model_version") != LIVE_ONLY_MODEL_VERSION):
        return None
    return _compare_live_markets(ordinary, study=True, phase_window=window, anchor=profile(league))


def _compare_live_markets(ordinary, *, study, phase_window=None, anchor=None):
    from scanners.ultra_live_scanner_v3 import UltraLiveScanner

    if not isinstance(ordinary, dict):
        return None
    version = ordinary.get("model_version")
    live_only = version in LIVE_ONLY_MODEL_VERSIONS if isinstance(version, str) else False
    recent_version = version == LIVE_PRESSURE_MODEL_VERSION
    if recent_version and not study:
        return None  # This version is research-only and has no public release route.
    if live_only:
        fixture_id, home_id, away_id = (ordinary.get(k) for k in ("fixture_id", "home_team_id", "away_team_id"))
        if ("prematch_prior_source" in ordinary or ordinary.get("live_data_quality") != "LOW"
                or not all(type(identifier) is int and identifier > 0 for identifier in (fixture_id, home_id, away_id))
                or home_id == away_id):
            return None
    else:
        from live_football_priors import PRIOR_MODEL, PRIOR_REVISION
        if (ordinary.get("prematch_prior_source") != PRIOR_MODEL
                or ordinary.get("model_version") != UltraLiveScanner.MODEL_VERSION + PRIOR_REVISION
                or ordinary.get("live_data_quality") != "MEDIUM"):
            return None
    stats, phase, red = [ordinary.get(key) for key in ("xg_data", "phase_data", "red_cards")]
    if not all(isinstance(v, dict) for v in (stats, phase, red)) or red.get("supported") is not True:
        return None
    status = red.get("status")
    home_cards, away_cards = red.get("home_count"), red.get("away_count")
    if (
        not isinstance(status, str)
        or type(home_cards) is not int
        or type(away_cards) is not int
        or (home_cards, away_cards)
        != {"VERIFIED_NONE": (0, 0), "HOME_DISMISSED_ADJUSTED": (1, 0), "AWAY_DISMISSED_ADJUSTED": (0, 1)}.get(
            status
        )
        or red.get("applied") is not bool(home_cards + away_cards)
    ):
        return None
    priors = (stats.get("home_prior"), stats.get("away_prior"))
    observed = (stats.get("home_xg"), stats.get("away_xg"))
    scores = score_pair({"home": ordinary.get("home_score"), "away": ordinary.get("away_score")})
    names = ordinary.get("home_team"), ordinary.get("away_team")
    minute, period = ordinary.get("minute"), phase.get("status")
    extra = phase.get("extra")
    timing = period_clock(period, minute, 0 if extra is None else extra)
    if (
        scores is None
        or selection_labels("ft_result", "draw", *names) is None
        or "extra" not in phase
        or timing is None
        or not 0 < minute < 90
        or not _numbers(observed, 20)
    ):
        return None
    remaining = 45 if period in ("1H", "HT") and minute >= 45 else 90 - minute
    if not _numbers((phase.get("remaining_minutes"),), 90) or phase["remaining_minutes"] != remaining:
        return None
    if live_only:
        if priors != (None, None) or minute < MIN_PUBLIC_LIVE_MINUTE:
            return None
        first_half = period in ("1H", "HT")
        if phase_window is None and extra not in (None, 0) and (not first_half or minute != 45):
            return None
        clock = UltraLiveScanner._regulation_clock({"short": period, "elapsed": minute, "extra": extra})
        native_elapsed = phase.get("elapsed_minutes")
        if (clock is None or not _numbers((native_elapsed,), 130) or native_elapsed != clock["elapsed_minutes"]
                or phase.get("horizon") != clock["horizon"]):
            return None
        # Validate the native clock, but use regulation playback for the rate:
        # 45+5 becoming HT 45+0 must not create a signal at unchanged xG.
        elapsed = min(minute, 45) if first_half else minute
        factors = (red.get("home_factor"), red.get("away_factor"))
        # The existing strength-independent dismissal law caps its boost at 2.
        # No-card data must never contribute a phantom adjustment.
        if (not _numbers(factors, 2) or min(factors) <= 0
                or (status == "VERIFIED_NONE" and factors != (1., 1.))):
            return None
        if phase_window is not None:
            validated_window = _phase_observations(phase_window, period, timing, observed)
            if validated_window is None:
                return None
            earlier, duration, latest_xg = validated_window
            earlier_xg = tuple(total - latest for total, latest in zip(observed, latest_xg, strict=True))
            measured = tuple((earlier_value * duration, latest_value * earlier)
                             for earlier_value, latest_value in zip(earlier_xg, latest_xg, strict=True))
            if not study and all(abs(old - new) <= 8 * max(math.ulp(old), math.ulp(new)) for old, new in measured):
                return []  # No measured pace or side change, even when earlier xG was unbalanced.

            # Hold the score, horizon, dismissal factors and exposure fixed.
            # The reference expects earlier pace for the latest interval;
            # the active law replaces that expectation with observed chances.
            prior_pace = sum(earlier_xg) / (2 * earlier)
            pseudo = tuple(_LIVE_ONLY_PSEUDO_MINUTES * prior_pace * factor for factor in factors)
            exposure = earlier + 2 * duration + _LIVE_ONLY_PSEUDO_MINUTES
            if anchor is not None:
                first, second, added = anchor
                # A half includes its stoppage goals already. Spread second-half
                # goals over 45 + allowance, not 45 plus extra goals on top.
                # Dismissals modify only the prior, not observed on-field xG.
                remaining += added
                future = tuple(
                    b + a * max(45 - minute, 0) / 45 if first_half
                    else b * remaining / (45 + added)
                    for a, b in zip(first, second, strict=True))
                pseudo = tuple(_LIVE_ONLY_PSEUDO_MINUTES * mean / remaining * factor
                               for mean, factor in zip(future, factors, strict=True))
            reference = tuple((xg + 2 * duration * (xg / earlier) + prior) / exposure * remaining
                              for xg, prior in zip(earlier_xg, pseudo, strict=True))
            rates = tuple((xg + 2 * latest + prior) / exposure * remaining
                          for xg, latest, prior in zip(earlier_xg, latest_xg, pseudo, strict=True))
        else:
            recent = _pressure_observations(ordinary.get("recent_pressure"), minute, extra, observed) if recent_version else None
            if recent_version and (recent is None or sum(observed) == 0):
                return None
            if (not recent_version and (sum(observed) == 0
                    or (not study and observed[0] == observed[1] and factors == (1., 1.)))):
                return []
            pooled_rate = sum(observed) / (2 * elapsed)
            reference = (pooled_rate * remaining,) * 2
            # Observed xG already contains the on-field state. Apply a dismissal
            # only to the unobserved symmetric pseudo-exposure, never to that xG.
            # Give each verified recent minute one additional unit of exposure.
            # Shot/corner counts corroborate the window; they are not extra xG.
            extra_exposure, recent_xg = recent or (0, (0., 0.))
            rates = tuple((xg + _LIVE_ONLY_PSEUDO_MINUTES * pooled_rate * factor + delta)
                          / (elapsed + _LIVE_ONLY_PSEUDO_MINUTES + extra_exposure) * remaining
                          for xg, factor, delta in zip(observed, factors, recent_xg, strict=True))
    else:
        basis = ordinary.get("breakdown")
        if not isinstance(basis, dict):
            return None
        rates = (basis.get("remaining_home_mean"), basis.get("remaining_away_mean"))
        # Safety bound above any representable supported scanner rate; never clip.
        if not _numbers(priors, 8) or not _numbers(rates, 256):
            return None
        reference = tuple(prior * remaining / 90 for prior in priors)
    # At neutral xG tempo the scanner computes the same intensity through several differently
    # ordered binary64 operations. Reconcile their rounding BEFORE summing Poisson terms:
    # a marginal can amplify one rate ULP into many output ULPs. Keep a real change to either team.
    rates = tuple(
        r0 if abs(r - r0) <= 8 * max(math.ulp(r), math.ulp(r0)) else r for r, r0 in zip(rates, reference)
    )
    if rates == reference and not study:
        return []
    live, baseline = _Law(rates, scores), _Law(reference, scores)
    candidates = []
    for (market, side), (event, template) in _CATALOG.items():
        if phase_window is not None and _CANONICAL[event] != (market, side):
            continue
        if not market_open(market, side, *scores):
            continue
        p, p0 = live.probability(event), baseline.probability(event)
        # Distinct laws can still produce the same outcome probability up to summation error.
        if study or (0.55 <= p < 1.0 and p - p0 > 8 * max(math.ulp(p), math.ulp(p0))):
            candidates.append(LiveMarketPick(market, side, template.format(home=names[0], away=names[1]), p, p0))
    return sorted(candidates, key=lambda v: (-v.lift, -v.probability, v.market, v.side))
