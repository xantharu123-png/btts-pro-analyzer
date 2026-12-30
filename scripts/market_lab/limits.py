"""Additional offline evidence. Never used as prices, predictions or tips."""

from collections import defaultdict

from .catalogue import WINDOWS, PARTS, periods, stakes, total, wilson

IDENTITY = ("Sport", "Paket", "ID", "Titel", "Auswahl", "Partie", "Quelle")


def bounds(row):
    """Extrema of winning stake / decided stake, all unknowns allowed either way."""
    vector = total(row)
    missing = int(row["Unbestimmt"])
    if missing < 1 or sum(vector) != int(row["Zählbare Fälle"]):
        raise ValueError("invalid partial evidence")
    wins, losses = stakes(vector)
    n = wins + losses + missing
    return wins / n, (wins + missing) / n


def _scenario(base, r, earlier, split):
    if split:
        x, y = split
        r = {**r, "A W/HW/P/HL/L": x, "B W/HW/P/HL/L": y}
    a, b, label = periods(r, earlier)
    if split:
        label = "bis 31.12.23 → ab 01.01.24"
    aw, al = stakes(a)
    bw, bl = stakes(b)
    prob = (aw + 1) / (aw + al + 2) if aw + al else None
    n = bw + bl
    rate = bw / n if n else None
    lo, hi = wilson(bw, n) if not (b[1] or b[3]) else (None, None)
    v = total(r)
    w, l = stakes(v)
    return {
        **base,
        "Regel": r["Zählung"],
        "Archiv": r["Archiv"],
        "Periode": r["Zeitfenster"],
        "Vorbehalt": r["Fehlt / Vorbehalt"],
        **dict(zip(PARTS, v, strict=True)),
        "Anteil": w / (w + l) if w + l else None,
        "Trennung": label,
        "A": "/".join(map(str, a)) if label else "",
        "B": "/".join(map(str, b)) if label else "",
        "p_A": prob,
        "B_Anteil": rate,
        "B_95_lo": lo,
        "B_95_hi": hi,
        "Brier": (bw * (1 - prob) ** 2 + bl * prob**2) / n
        if n and prob is not None and not (a[1] or a[3] or b[1] or b[3])
        else None,
    }


def _variants(r, data):
    if not data:
        if r.get("Beleg") in {"basket/neu.csv", "sets/neu.csv"}:
            raise ValueError("missing scenario history " + r["Quelle"])
        yield r, {}
        return
    histories = defaultdict(dict)
    by_contract = {}
    for h in data:
        rule, source, period = h["Regel"], h["QuelleDaten"], h["Zeitraum"]
        key = r["Quelle"], rule, source
        history = histories[key]
        if period in history or not sum(total(h)):
            raise ValueError("duplicate or empty scenario")
        history[period] = total(h)
        by_contract[key, period] = h
    original = r["Quelle"], r["Zählung"], r["Archiv"]
    if histories[original].get(r["Zeitfenster"]) != total(r):
        raise ValueError("different original scenario " + r["Quelle"])
    for key, history in sorted(histories.items()):
        _, rule, source = key
        prior = {p for t in history for p in WINDOWS.get(t, ())}
        for period in sorted(history.keys() - prior):
            h = by_contract[key, period]
            yield (
                {
                    **r,
                    "Zählung": rule,
                    "Archiv": source,
                    "Zeitfenster": period,
                    "Fehlt / Vorbehalt": h["Fehlt"],
                    **{k: h[k] for k in PARTS},
                    "A W/HW/P/HL/L": "",
                    "B W/HW/P/HL/L": "",
                },
                histories,
            )


def _sensitivity(base, scenarios):
    groups = defaultdict(list)
    for s in scenarios:
        if s["Anteil"] is not None:
            groups[s["Archiv"], s["Periode"], sum(total(s))].append(s)
    for (source, period, n), group in groups.items():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda s: (s["Anteil"], s["Regel"]))
        low, high = ordered[0], ordered[-1]
        yield {
            **base,
            "Archiv": source,
            "Periode": period,
            "Fälle": n,
            "Regeln": len(group),
            "Tief": low["Anteil"],
            "Hoch": high["Anteil"],
            "Spanne": high["Anteil"] - low["Anteil"],
            "Seitenwechsel": low["Anteil"] < 0.5 < high["Anteil"],
            "Regel tief": low["Regel"],
            "Regel hoch": high["Regel"],
        }


def compare(positions, variants=(), splits=None):
    """One record per non-direct line. Scenarios are separate, not extra samples."""
    indexed = defaultdict(list)
    for h in variants:
        if h["Status"] == "bedingt":
            indexed[h["Quelle"]].append(h)
    items, scenarios, changes = [], [], []
    for r in positions:
        status = r["Status"]
        if status == "direkt":
            continue
        key = r["Quelle"]
        n = sum(total(r))
        if n != int(r["Zählbare Fälle"]) or (status == "offen") != (n == 0):
            raise ValueError("invalid counts " + key)
        base = {k: r[k] for k in IDENTITY}
        group = []
        if status == "bedingt":
            if int(r["Unbestimmt"] or 0):
                raise ValueError("incomplete conditional sample")
            for v, history in _variants(r, indexed.get(key)):
                group.append(_scenario(base, v, history, (splits or {}).get(key)))
            scenarios.extend(group)
            changes.extend(_sensitivity(base, group))
        lo, hi = bounds(r) if status == "Teilgrenze" else (None, None)
        items.append(
            {
                **base,
                "Status": status,
                "Archiv": r["Archiv"],
                "Periode": r["Zeitfenster"],
                "Regel": r["Zählung"],
                "Vorbehalt": r["Fehlt / Vorbehalt"],
                "Bekannt": n,
                **dict(zip(PARTS, total(r), strict=True)),
                "Unbestimmt": r["Unbestimmt"],
                "Untergrenze": lo,
                "Obergrenze": hi,
                "Szenarien": len(group),
                "Zeitvergleiche": sum(
                    s["p_A"] is not None and s["B_Anteil"] is not None for s in group
                ),
            }
        )
    return items, scenarios, changes
