"""Store only the research probability joined to a frozen E-sport forecast."""

from math import isfinite


PAIR_SCHEMA = """
CREATE TABLE IF NOT EXISTS esports_shadow_pairs (
    match_id INTEGER NOT NULL,
    logged_at TEXT NOT NULL,
    source_input_hash TEXT NOT NULL CHECK (length(source_input_hash) = 64),
    variant TEXT NOT NULL,
    probability REAL NOT NULL CHECK (probability BETWEEN 0 AND 1),
    PRIMARY KEY (match_id, variant)
)
"""


def record_pair(connection, *, match_id, logged_at, source_input_hash, original):
    """Called once for a new ledger row with its same-call model inputs."""
    from esports_recency import RECENCY_VERSION, recency_probability

    try:
        probability = recency_probability(original)
    except (KeyError, TypeError, ValueError, OverflowError):
        # Missing evidence for a research variant cannot invalidate the base.
        return
    if not isfinite(probability) or not 0 <= probability <= 1:
        return
    connection.execute(
        "INSERT INTO esports_shadow_pairs VALUES (?, ?, ?, ?, ?)",
        (match_id, logged_at, source_input_hash, RECENCY_VERSION, probability),
    )
