"""Store only the research probability joined to a frozen E-sport forecast."""

from math import isfinite

# Least squares on 534 normal series (1 Sep to 1 Nov 2026 Zurich,
# results known before the split). Frozen; never fitted in the ticker.
CALIBRATION_VERSION = "pooled-shrink-20261101-v1"
SHRINK_ALPHA = 0.7221213663075889


def shrink_probability(p, alpha=SHRINK_ALPHA):
    if not (type(p) in (float, int) and 0 <= p <= 1 and 0 <= alpha <= 1):
        raise ValueError("invalid series calibration")
    return .5 + alpha * (p - .5)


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


def record_pair(connection, *, match_id, logged_at, source_input_hash, original, selected_probability):
    """Called once for a new ledger row with its same-call model inputs."""
    from esports_recency import RECENCY_VERSION, recency_probability

    if type(selected_probability) in (float, int) and .5 <= selected_probability <= 1:
        connection.execute(
            "INSERT INTO esports_shadow_pairs VALUES (?, ?, ?, ?, ?)",
            (match_id, logged_at, source_input_hash, CALIBRATION_VERSION, shrink_probability(selected_probability)),
        )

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
