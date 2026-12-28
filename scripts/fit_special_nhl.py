"""Offline verification of the frozen NHL role + ice time scoring model.

Usage: python scripts/fit_special_nhl.py PATH/TO/team-spieler-linien.csv
Input is aggregated counts only. No API, credentials or database connection.
"""
import argparse
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from special_nhl import _TRAINING, _probability


def brier(p, hits, n):
    return hits * (1.0 - p)**2 + (n - hits) * p**2


def check(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    total = err1 = err2 = 0
    for role, label in (("F", "Sturm"), ("D", "Verteidigung")):
        def sample(group):
            found = [
                row for row in rows
                if row["rolle"] == label and row["gruppe"] == group
                and row["markt"] == "Punkte" and row["mindestens"] == "1"
            ]
            assert len(found) == 1
            r = found[0]
            return [int(r[key]) for key in ("a_gewonnen", "a_n", "b_gewonnen", "b_n")]

        games = [sample(s) for s in ("Vorher <14 Min", "Vorher 14 bis <18 Min", "Vorher ab 18 Min")]
        assert tuple((w, n) for w, n, _, _ in games) == _TRAINING[role]
        baseline = sum(g[0] for g in games) / sum(g[1] for g in games)
        for m, (_, _, w, n) in zip((13, 14, 18), games, strict=True):
            p = _probability(role, m)
            err1 += brier(p, w, n)
            err2 += brier(baseline, w, n)
            total += n
            print(f"{role} {m}: {w}/{n} = {w/n:.5f}, prior {p:.5f}, role mean {baseline:.5f}")
    print(f"n={total}; role+minutes={err1/total:.6f}; role={err2/total:.6f}; delta={(err2-err1)/total:.6f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    check(parser.parse_args().archive)
