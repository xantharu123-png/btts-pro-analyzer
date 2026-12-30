"""Additional contract tests are independent panels, not missing bookmaker outcomes."""

from collections import defaultdict
import re

from .catalogue import counts, plus, stakes, wilson, records


def key(r):
    """Strict contract crosswalk to model codes; NEVER a price or fixture join."""
    if r["periode"] != "FT" or r["komplement"] != "0":
        return None
    name, side, line, kind = (r[k] for k in ("markt", "auswahl", "linie", "basis"))
    if kind == "Tore" and not line:
        return {
            "1X2": {"1": "RESULT_HOME", "X": "RESULT_DRAW", "2": "RESULT_AWAY"},
            "Doppelte Chance": {"1X": "DC_1X", "X2": "DC_X2", "12": "DC_12"},
            "Beide treffen": {"Ja": "BTTS_YES", "Nein": "BTTS_NO"},
        }.get(name, {}).get(side)
    if not re.fullmatch(r"[0-9]+\.5", line):
        return None
    if name == "Ergebnis + Gesamtzahl" and kind == "Tore":
        m = re.fullmatch(r"(1X|X2|12) \+ (Über|Unter)", side)
        if not m:
            return None
        return (
            "RESULT_TOTAL_"
            + m[1]
            + ("_OVER_" if m[2] == "Über" else "_UNDER_")
            + line.replace(".", "_")
        )
    if kind not in ("Tore", "Ecken") or side not in ("Über", "Unter"):
        return None
    stem = {"Gesamtzahl": "TOTAL", "Gesamtzahl 1": "HOME", "Gesamtzahl 2": "AWAY"}.get(
        name
    )
    if not stem:
        return None
    if kind == "Ecken":
        stem = "CORNERS" if stem == "TOTAL" else stem + "_CORNERS"
    return stem + ("_OVER_" if side == "Über" else "_UNDER_") + line.replace(".", "_")


def terms(a, b):
    w, l = stakes(a)
    x, y = stakes(b)
    n = x + y
    if not n or not w + l:
        return {}
    p = (w + 1) / (w + l + 2)
    binary = not any((a[1], a[3], b[1], b[3]))
    lo, hi = wilson(x, n) if binary else (None, None)
    return dict(
        n_A=w + l,
        p_A=p,
        n_B=n,
        W_B=b[0],
        HW_B=b[1],
        Push_B=b[2],
        HL_B=b[3],
        L_B=b[4],
        Anteil_B=x / n,
        Wilson_B_unten=lo,
        Wilson_B_oben=hi,
        Brier_B=(x * (1 - p) ** 2 + y * p * p) / n if binary else None,
        Basis_A=None,
        Brier_Vorteil=None,
    )


def team_panels(rows, football=False):
    names = (
        ("sieg", "halbsieg", "push", "halbverlust", "verlust")
        if football
        else ("gewonnen", "halbgewonnen", "push", "halbverloren", "verloren")
    )
    for r in rows:
        if not football and int(r["offen"]):
            continue
        a, b, all_games = (
            counts(r[p + k] for k in names)
            for p in (("nov_", "dez_", "") if football else ("a_", "b_", ""))
        )
        if plus(a, b) != all_games or sum(all_games) != int(
            r["n" if football else "spiele"]
        ):
            raise ValueError("contract split mismatch")
        stats = terms(a, b)
        if not stats:
            continue
        yield dict(
            Sport=r["sport"],
            Kontext=r["basis"] if football else r["liga"],
            Format=r["wertung"],
            Abschnitt=r["periode"] if football else "Spiel",
            Markt=r["markt"],
            Auswahl=r["auswahl"],
            Linie=r["linie"],
            Bezug="",
            Seite="",
            **stats,
        )


def set_panels(rows):
    keys = (
        "Sport",
        "Format",
        "Bezug",
        "Abschnitt",
        "Markt",
        "Seite",
        "Linie",
        "Auswahl",
    )
    table = defaultdict(dict)
    for r in rows:
        if r["Phase"] not in ("früh", "spät"):
            continue  # no second counting of alternate era split
        segment = r["Gruppe"], r["Phase"]
        cell = table[tuple(r[k] for k in keys)]
        if segment in cell:
            raise ValueError("duplicate segment")
        v = counts((r["gewonnen"], 0, r["Push"], 0, r["verloren"]))
        if sum(v) != int(r["n"]):
            raise ValueError("incorrect game count")
        cell[segment] = v
    for contract, cell in table.items():
        for (label, phase), b in cell.items():
            if phase != "spät" or (label, "früh") not in cell:
                continue
            stats = terms(cell[label, "früh"], b)
            if not stats:
                continue
            if label != "Alle" and ("Alle", "früh") in cell:
                # Compare the same later segment against a pooled early probability.
                base = terms(cell["Alle", "früh"], b)
                if base:
                    stats.update(
                        Basis_A=base["p_A"],
                        Brier_Vorteil=base["Brier_B"] - stats["Brier_B"],
                    )
            yield dict(zip(keys, contract), Kontext=label, **stats)


def panels(v):
    yield from team_panels(records(v / "fussball-maerkte.csv"), True)
    yield from team_panels(records(v / "team-maerkte.csv"))
    for file in ("volleyball", "esport", "tennis", "cricket"):
        yield from set_panels(records(v / f"sets-{file}.csv"))
