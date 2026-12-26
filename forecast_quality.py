"""Price-independent scoring of already verified, settled binary predictions."""
from math import log


def empty_scores():
    return dict(settled=0, hits=0, expected=0., brier=None, log_loss=None, gap_pp=None)


def add_score(totals, probability, hit):
    if (type(probability) not in (float, int) or not 0 <= probability <= 1
            or type(hit) not in (bool, int) or hit not in (0, 1)):
        raise ValueError("Invalid settled probability pair")
    n = totals["settled"]
    p = min(1 - 1e-12, max(1e-12, probability))
    totals["hits"] += int(hit)
    totals["expected"] += probability
    totals["settled"] = n + 1
    totals["brier"] = ((totals["brier"] or 0.) * n + (probability - hit)**2) / (n+1)
    totals["log_loss"] = ((totals["log_loss"] or 0.) * n - log(p if hit else 1-p)) / (n+1)
    totals["gap_pp"] = 100 * (totals["expected"] - totals["hits"]) / (n+1)
