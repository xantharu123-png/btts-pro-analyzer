"""Price-blind screen of the audited position ledger, not a list of app tips."""

import csv
import math
from collections import Counter, defaultdict

SPORTS = {
    "Fußball": 638,
    "Eishockey": 302,
    "Basketball": 381,
    "Handball": 73,
    "Cricket": 148,
    "E-Sport": 25,
    "Tennis": 43,
    "Volleyball": 54,
}
PARTS = ("W", "HW", "P", "HL", "L")
STATUS = ("direkt", "bedingt", "Teilgrenze", "nur Vergleich", "offen")
# Ordered, disjoint periods audited for the same event, competition and contract only.
WINDOWS = {
    "2024/25": ("2022/23", "2023/24"),
    "2026": ("2025",),
    "2025–2026": ("2010–2024",),
    "07/2024–27.12.2026": ("2011–06/2022", "2022/23–2023/24"),
    "2026-11-01–2026-12-27": ("2026-09-02–2026-10-30",),
}
EMPTY = (0,) * 5


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, delimiter=";"):
            if None in r or None in r.values():
                raise ValueError(f"broken line in {path.name}")
            yield r


def counts(values):
    result = tuple(int(v) for v in values)
    if len(result) != 5 or min(result) < 0:
        raise ValueError("invalid settlement vector")
    return result


def total(row):
    return counts(row[k] for k in PARTS)


def plus(x, y):
    return tuple(a + b for a, b in zip(x, y, strict=True))


def wilson(h, n, z=1.959963984540054):
    if not n:
        return None, None
    t = z * z
    delta = z * math.sqrt(h * (1 - h / n) + t / 4)
    return max(0, (h + t / 2 - delta) / (n + t)), min(1, (h + t / 2 + delta) / (n + t))


def stakes(v):
    w, hw, _, hl, l = v
    return w + hw / 2, l + hl / 2


def periods(r, hist):
    a, b = (r[f"{s} W/HW/P/HL/L"] for s in "AB")
    if a or b:
        first, last = counts(a.split("/")), counts(b.split("/"))
        if plus(first, last) != total(r):
            raise ValueError("inconsistent split " + r["Quelle"])
        return first, last, "A/B · Archiv"
    key = r["Quelle"], r["Zählung"], r["Archiv"]
    earlier = WINDOWS.get(r["Zeitfenster"], ())
    evidence = hist.get(key, {})
    earlier = tuple(t for t in earlier if t in evidence)
    if earlier:
        frozen = EMPTY
        for t in earlier:
            frozen = plus(frozen, evidence[t])
        return frozen, total(r), " + ".join(earlier) + " → " + r["Zeitfenster"]
    return EMPTY, EMPTY, ""


def _score(r, a, b, period):
    direct = r["Status"] == "direkt"
    v = total(r) if direct else EMPTY
    aw, al = stakes(a)
    bw, bl = stakes(b)
    n = bw + bl
    p = (aw + 1) / (aw + al + 2) if aw + al else None
    rate = bw / n if n else None
    binary = not (a[1] or a[3] or b[1] or b[3])
    lo, hi = wilson(bw, n) if binary else (None, None)
    score = (
        None
        if not binary or p is None or not n
        else (bw * (1 - p) ** 2 + bl * p**2) / n
    )
    win, loss = stakes(v)
    return {
        **{
            k: r[k]
            for k in (
                "Sport",
                "Paket",
                "ID",
                "Titel",
                "Auswahl",
                "Quelle",
                "Partie",
                "Status",
                "Archiv",
                "Zählung",
                "Zeitfenster",
            )
        },
        "Hindernis": r.get("Fehlt / Vorbehalt") or r.get("Ursprünglicher Grund") or ""
        if not direct
        else "",
        "Testzeit": period,
        "Archiv_n": sum(v) if direct else None,
        "Archiv_Anteil": win / (win + loss) if win + loss else None,
        **dict(zip(PARTS, v if direct else (None,) * 5)),
        "W_A": a[0],
        "HW_A": a[1],
        "Push_A": a[2],
        "HL_A": a[3],
        "L_A": a[4],
        "n_A": aw + al,
        "p_A": p,
        "W_B": b[0],
        "HW_B": b[1],
        "Push_B": b[2],
        "HL_B": b[3],
        "L_B": b[4],
        "n_B": n,
        "Anteil_B": rate,
        "Wilson_B_unten": lo,
        "Wilson_B_oben": hi,
        "Brier_B": score,
        "Abweichung_B": rate - p if score is not None else None,
        "Art": "Halblinien-Anteile"
        if not binary
        else "volle Entscheidungen"
        if period
        else "",
        "Vertreter": False,
    }


def bind(first, positions):
    def index(rows):
        d = {}
        for r in rows:
            if r["Quelle"] in d:
                raise ValueError("duplicate original ID")
            d[r["Quelle"]] = tuple(
                r[k] for k in ("ID", "Titel", "Sport", "Paket", "Auswahl", "Partie")
            )
        return d

    if index(first) != index(positions):
        raise ValueError("changed market/selection")


def review(titles, positions, *, history=(), splits=None):
    registry = {}
    for t in titles:
        if t["ID"] in registry or int(t["Auswahlen"]) <= 0:
            raise ValueError("duplicate or empty market")
        registry[t["ID"]] = t
    hist = defaultdict(dict)
    for h in history:
        if h["Status"] != "exakt":
            continue
        table = hist[h["Quelle"], h["Regel"], h["QuelleDaten"]]
        if h["Zeitraum"] in table:
            raise ValueError("duplicate historical period " + h["Quelle"])
        table[h["Zeitraum"]] = total(h)
    rows = []
    seen = set()
    groups = defaultdict(list)
    for r in positions:
        key = r["ID"]
        t = registry.get(key)
        if (
            not t
            or any(t[k] != r[k] for k in ("Sport", "Titel", "Paket"))
            or not r["Quelle"]
            or r["Quelle"] in seen
            or r["Status"] not in STATUS
        ):
            raise ValueError("unbound position " + r["Quelle"])
        seen.add(r["Quelle"])
        a, b, period = EMPTY, EMPTY, ""
        if r["Status"] == "direkt":
            if (
                r.get("Unbestimmt") not in ("0", "")
                or not sum(total(r))
                or int(r.get("Zählbare Fälle") or sum(total(r))) != sum(total(r))
            ):
                raise ValueError("incomplete receipt " + r["Quelle"])
            if splits and r["Quelle"] in splits:
                x, y = splits[r["Quelle"]]
                a, b, period = periods(
                    dict(r, **{"A W/HW/P/HL/L": x, "B W/HW/P/HL/L": y}), hist
                )
                period = "bis 31.12.23 → ab 01.01.24"
            else:
                a, b, period = periods(r, hist)
        scored = _score(r, a, b, period)
        groups[key].append(scored)
        rows.append(scored)

    questions = []
    for key, t in sorted(registry.items()):
        sample = groups[key]
        if len(sample) != int(t["Auswahlen"]):
            raise ValueError("missing positions " + key)
        candidates = [r for r in sample if r["p_A"] is not None]

        # One reproducible research question per title, picked by period A
        # lower bound (full wins per resolved ticket, partial wins never rounded up).
        def priority(r):
            lower = wilson(r["W_A"], sum(r[k] for k in ("W_A", "HW_A", "HL_A", "L_A")))[
                0
            ]
            return -lower, -r["n_A"], r["Quelle"]

        chosen = min(candidates, key=priority) if candidates else None
        if chosen:
            chosen["Vertreter"] = True
        tally = Counter(r["Status"] for r in sample)
        if any(k in t and int(t[k]) != tally[k] for k in STATUS):
            raise ValueError("inconsistent grade count " + key)
        reason = Counter(r["Hindernis"] for r in sample if r["Hindernis"])
        q = {k: t[k] for k in ("Sport", "Paket", "ID", "Titel", "Auswahlen")}
        q.update({k: tally[k] for k in STATUS})
        q["Zeitmodelle"] = len(candidates)
        q["Spättests"] = sum(r["p_A"] is not None and r["n_B"] > 0 for r in sample)
        q["Lücke"] = reason.most_common(1)[0][0] if reason else ""
        for k in (
            "Quelle",
            "Auswahl",
            "Archiv",
            "Zählung",
            "Testzeit",
            "n_A",
            "p_A",
            "n_B",
            "W_B",
            "HW_B",
            "Push_B",
            "HL_B",
            "L_B",
            "Anteil_B",
            "Wilson_B_unten",
            "Wilson_B_oben",
            "Brier_B",
            "Abweichung_B",
        ):
            q[k] = chosen[k] if chosen else None
        questions.append(q)
    return rows, questions
