"""Replay the pinned local settlement routines on both sides of 1 January.

This adapter does not invoke any collectors, remote helpers or report writers.
"""

import hashlib
import importlib.util
import json
from collections import defaultdict
from datetime import date
from pathlib import Path
import sys

PINS = {
    "runner.py": "9352bd74173660118618c08d5d9afa37f0575e6e38ea5229868bf281abdeef11",
    "periods.py": "113d750ff04ffea2a3fb8a90a62cea0a6c2d847d7fe278c3c1da3e6a2b4f4b59",
    "team-zuordnung.py": "b98a98dfdee2d18d7e6ffd9023aaf5fb81d72b44f1dc8dc68083c31c4862a474",
    "team-maerkte.py": "172c89727ade13e4dd58eab49870caa3c848f3f0121784dda994033e81413b57",
}


def split(days, values):
    tally = [[0] * 5, [0] * 5]
    for day, grade in zip(days, values, strict=True):
        idx = (2, 1, 0, -1, -2).index(grade)
        tally[date.fromisoformat(day) >= date(2024, 1, 1)][idx] += 1
    return tuple("/".join(map(str, x)) for x in tally)


def _rules(root):
    old = root / "spinbetter-20261228/vollkatalog"
    folder = root / "wettarten-nachpruefung-20261230/puck"
    for name, digest in PINS.items():
        p = (old if name.startswith("team-") else folder) / name
        if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            raise ValueError("review updated archive adapter first: " + name)

    def load(name):
        s = importlib.util.spec_from_file_location(name, folder / (name + ".py"))
        m = importlib.util.module_from_spec(s)
        s.loader.exec_module(m)
        return m

    runner = load("runner")
    if "runner" in sys.modules:
        raise RuntimeError("run the research reader in a separate interpreter")
    sys.modules["runner"] = runner
    try:
        return load("periods")
    finally:
        del sys.modules["runner"]


def replayable(r, *, conditional=False):
    return r["Sport"] == "Eishockey" and (
        r["Status"] == "direkt"
        or (
            conditional
            and r["Status"] == "bedingt"
            and r["Archiv"].endswith(" · hockey-top5-20261016/source-2023-01.json")
        )
    )


def replay(root: Path, positions, *, conditional=False):
    if not __debug__:
        raise ValueError("archival assertions required")
    rules = _rules(root)
    tables = rules.archive()
    dates = {}
    for league in json.loads(
        (root / "hockey-top5-20261016/source-2023-01.json").read_text(encoding="utf8")
    )["leagues"]:
        k = league["definition"]["league_id"]
        if k in tables:
            dates[k] = [
                g["date"][:10] for g in league["rows"] if rules.unpack(g) is not None
            ]
    wanted = {
        r["Quelle"]: r for r in positions if replayable(r, conditional=conditional)
    }
    groups = defaultdict(list)
    for r in rules.rows:
        groups[r["Quelle"].rsplit(":", 1)[0]].append(rules.selection(r))
    out = {}
    for r in rules.rows:
        q = r["Quelle"]
        if q not in wanted:
            continue
        k = rules.codes[rules.eid(r)]
        if not wanted[q]["Archiv"].startswith(rules.names[k] + " · "):
            raise ValueError(q)
        vector, _ = rules.settle(tables[k], r, groups[q.rsplit(":", 1)[0]])
        out[q] = split(dates[k], vector)
    if set(out) != set(wanted):
        raise ValueError("missing period grades")
    return out
