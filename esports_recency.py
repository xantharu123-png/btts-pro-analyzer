"""One preregistered prospective Elo comparison; never a production forecast."""

from datetime import datetime
from math import exp2

from context_models.esports_live import EsportsOriginal, _restore_record
from esports_elo import (
    ELO_BASE,
    ELO_BO1_K_MULTIPLIER,
    ELO_ITERATIONS,
    ELO_K_FACTOR,
    _subgraph_matches,
    expected_score,
)


RECENCY_VERSION = "esports-subgraph-elo-v3-half-life-60d-paired-v1"
RECENCY_HALF_LIFE_DAYS = 60.0


def recency_probability(original: EsportsOriginal) -> float:
    """Probability (0–1) of the same side chosen by the original forecast.

    Reuse exactly its verified windows and graph. Only the K-factor per game
    changes: scale by the half-life from recorded result end to model cutoff.
    No prices, API calls, reconstructed inputs, or forecast changes.
    """
    if not isinstance(original, EsportsOriginal):
        raise TypeError("same-call original is required")
    value = original.to_dict()
    consumed = value["consumed"]
    if not consumed["is_prematch"]:
        raise ValueError("the prospective comparison is prematch only")
    clock = datetime.fromisoformat(value["cutoff"])
    a, b = consumed["team1_id"], consumed["team2_id"]
    histories = [[_restore_record(row) for row in consumed["windows"][side]] for side in ("team1", "team2")]
    ends = {row["match_id"]: datetime.fromisoformat(row["end_at"]) for history in histories for row in history}
    matches = _subgraph_matches(*histories, a, b)
    weighted = []
    for match in matches:
        end = ends[match["match_id"]]
        if end.utcoffset() is None or end >= clock:
            raise ValueError("the comparison requires verified pre-cutoff result times")
        age_days = (clock - end).total_seconds() / 86400.0
        scale = exp2(-age_days / RECENCY_HALF_LIFE_DAYS)
        weighted.append((match, ELO_K_FACTOR * scale * (ELO_BO1_K_MULTIPLIER if match["bo1"] else 1.0)))
    ratings = {}
    for _ in range(ELO_ITERATIONS):
        for match, k in weighted:
            team, opponent = match["team_id"], match["opponent_id"]
            first, second = ratings.get(team, ELO_BASE), ratings.get(opponent, ELO_BASE)
            delta = k * (float(match["won"]) - expected_score(first, second))
            ratings[team], ratings[opponent] = first + delta, second - delta
    p_a = expected_score(ratings.get(a, ELO_BASE), ratings.get(b, ELO_BASE))
    return p_a if value["outputs"]["selection_side"] == "team1" else 1.0 - p_a
