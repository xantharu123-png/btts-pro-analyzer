"""Read-only market lab for period-complete basketball results."""

import json
import re
import sys
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

BOARDS = {
    "402558452": ("NBA", "Phoenix Suns Golden State Warriors"),
    "402541486": ("NBA", "Toronto Raptors New Orleans Pelicans"),
    "401578880": ("Euroleague", "Real Madrid – Dubai"),
}


def aggregate(rows, cutoff):
    """Only histograms per section; never send out teams, games or raw records."""
    games = Counter()
    days = defaultdict(Counter)
    cells = defaultdict(lambda: defaultdict(Counter))
    unique = {}
    conflict = set()
    if cutoff.tzinfo is None:
        raise ValueError("missing timezone")
    for r in rows:
        if r.get("source") != "API-Basketball" or r.get("provider") != "API-Basketball":
            continue
        key = r.get("event_id")
        if not key or unique.setdefault(key, r) != r:
            conflict.add(key)
    for key, g in unique.items():
        if key in conflict:
            continue
        try:
            valid = _checked_game(g, cutoff)
        except (TypeError, ValueError, KeyError, OverflowError):
            continue
        if valid is None:
            continue
        day, summary = valid
        league = g["league"]
        games[league] += 1
        days[league][day] += 1
        for segment, score in summary.items():
            cells[league][segment][score] += 1
    return dict(
        as_of=cutoff.isoformat(),
        games=dict(games),
        days=dict(days),
        cells={
            lg: {
                segment: [[x, y, n] for (x, y), n in sorted(counts.items())]
                for segment, counts in table.items()
            }
            for lg, table in cells.items()
        },
    )


def measure(r, summary):
    from .catalogue import wilson

    if (
        r["Sport"] != "Basketball"
        or r["Status"] != "offen"
        or r["Fehlt / Vorbehalt"] != "Abschnittsstände fehlen"
    ):
        return None
    board = BOARDS.get(r["Quelle"].split(":")[0])
    if not board or board[1] != r["Partie"] or not summary["games"].get(board[0]):
        return None
    league = board[0]
    name = r["Titel"]
    segment = {
        "Sieg nach Vierteln": "Viertelbilanz",
        "Gesamtzahl unentschiedene Viertel": "Viertelbilanz",
        "Eine der Halbzeiten endet unentschieden": "Halbzeitremis",
    }.get(name)
    if not segment:
        match = re.search(r"\. ([1-4]\. (?:Halbzeit|Viertel))$", name)
        if not match:
            return None
        segment = match[1]
    outcomes = Counter()
    for x, y, n in summary["cells"][league][segment]:
        if any(type(t) != int or t < 0 for t in (x, y, n)) or not n:
            raise ValueError("invalid histogram")
        score = settle(name, r["Auswahl"], {segment: (x, y)})
        if score is None:
            return None
        outcomes[score] += n
    if sum(outcomes.values()) != summary["games"][league]:
        raise ValueError("missing or duplicate results")
    w, p, l = outcomes[1], outcomes[0], outcomes[-1]
    lo, hi = wilson(w, w + l)
    return {
        **{k: r[k] for k in ("ID", "Paket", "Titel", "Auswahl", "Quelle", "Partie")},
        "Liga": league,
        "Abschnitt": segment,
        "n": w + p + l,
        "W": w,
        "P": p,
        "L": l,
        "Anteil": w / (w + l) if w + l else None,
        "Wilson_unten": lo,
        "Wilson_oben": hi,
    }


def _checked_game(g, cutoff):
    if g["league"] not in {"NBA", "Euroleague"} or g["status"] != "complete":
        return None
    start = datetime.fromisoformat(g["start_time"])
    at = datetime.fromisoformat(g["observed_at"])
    if not start < at <= cutoff or g["home_team_id"] == g["away_team_id"]:
        return None
    q = g["quarters"]
    summary = features(q)
    a, b = map(sum, zip(*q, strict=True))
    extra = g["overtime"]
    if g["overtime_total"] is not None:
        if extra:
            return None
        extra = [g["overtime_total"]]
    for x, y in extra:
        if a != b or any(type(n) != int or n < 0 for n in (x, y)):
            return None
        a += x
        b += y
    if a == b or (a, b) != (g["home_score"], g["away_score"]):
        return None
    return start.astimezone(timezone.utc).date().isoformat(), summary


def flag(boolean):
    return 1 if boolean else -1


def side(delta):
    return int(delta > 0) - int(delta < 0)


def features(quarters):
    if len(quarters) != 4 or any(
        len(q) != 2 or any(type(n) != int or not 0 <= n <= 999 for n in q)
        for q in quarters
    ):
        raise ValueError("four complete regulation quarters required")
    data = {f"{i}. Viertel": tuple(p) for i, p in enumerate(quarters, 1)}
    for i in (1, 2):
        data[f"{i}. Halbzeit"] = tuple(
            map(sum, zip(*quarters[2 * i - 2 : 2 * i], strict=True))
        )
    data["Viertelbilanz"] = (
        sum(x > y for x, y in quarters),
        sum(x < y for x, y in quarters),
    )
    data["Halbzeitremis"] = (
        int(
            any(data[f"{i}. Halbzeit"][0] == data[f"{i}. Halbzeit"][1] for i in (1, 2))
        ),
        0,
    )
    return data


def grade(title, selection, quarters):
    return settle(title, selection, features(quarters))


def settle(title, selection, data):
    if title == "Sieg nach Vierteln" and selection in ("S1", "S2", "X"):
        x, y = data["Viertelbilanz"]
        return flag(selection == ("S1" if x > y else "S2" if y > x else "X"))
    if title == "Gesamtzahl unentschiedene Viertel" and selection in (
        "0.5 Über",
        "0.5 Unter",
    ):
        return flag((sum(data["Viertelbilanz"]) < 4) == (selection == "0.5 Über"))
    if title == "Eine der Halbzeiten endet unentschieden" and selection in (
        "Ja",
        "Nein",
    ):
        return flag(bool(data["Halbzeitremis"][0]) == (selection == "Ja"))
    m = re.fullmatch(r"(.+)\. ([1-4]\. (?:Halbzeit|Viertel))", title)
    if not m or m[2] not in data:
        return None
    name = m[1]
    x, y = data[m[2]]
    event = "1" if x > y else "2" if x < y else "X"
    if name == "1X2" and selection in ("S1", "X", "S2"):
        return flag(event == selection[-1])
    if name == "Doppelte Chance" and selection in ("1X", "12", "2X", "X2"):
        return flag(event in selection)
    values = {"Gesamtzahl": x + y, "Gesamtzahl 1": x, "Gesamtzahl 2": y}
    line = re.fullmatch(r"(\d+(?:\.5)?) (Über|Unter)", selection)
    if name in values and line:
        return side(values[name] - float(line[1])) * (1 if line[2] == "Über" else -1)
    spread = re.fullmatch(r"([12]) \(([+-]?\d+(?:\.5)?)\)", selection)
    if name == "Handicap" and spread:
        return side((x - y if spread[1] == "1" else y - x) + float(spread[2]))
    parity = {
        "Gesamtzahl Gerade": x + y,
        "Individuell Gesamtzahl 1 Gerade": x,
        "Individuell Gesamtzahl 2 Gerade": y,
    }
    if name in parity and selection in ("Ja", "Nein"):
        return flag((parity[name] % 2 == 0) == (selection == "Ja"))
    yes_no = re.fullmatch(r"(\d+) Punkte oder mehr - (Ja|Nein)", selection)
    if name == "Beide Teams erzielen jeweils N Punkte" and yes_no:
        return flag((min(x, y) >= int(yes_no[1])) == (yes_no[2] == "Ja"))
    ranges = {
        "Genaue Gesamtzahl": x + y,
        "Gezamtzahl 1 im Zeitabschnitt": x,
        "Gezamtzahl 2 im Zeitabschnitt": y,
    }
    bracket = re.fullmatch(r"Von (\d+) bis (\d+) - (Ja|Nein)", selection)
    if name in ranges and bracket and int(bracket[1]) <= int(bracket[2]):
        return flag(
            (int(bracket[1]) <= ranges[name] <= int(bracket[2])) == (bracket[3] == "Ja")
        )
    if name in ("Genaue Punktedifferenz", "Gewinnspanne", "Gewinnt mit"):
        if selection == "X":
            return flag(x == y)
        margin = re.fullmatch(
            r"S([12]) mit (\d+)(?:(?: - |:)(\d+)| oder mehr)(?: Punkten)?(?: - Ja)?",
            selection,
        )
        if margin:
            diff = x - y if margin[1] == "1" else y - x
            return flag(
                int(margin[2]) <= diff and (not margin[3] or diff <= int(margin[3]))
            )
    combo = re.fullmatch(r"S([12]) Und G([UÜ]) (\d+\.5) - Ja", selection)
    if combo and name == f"{combo[1]}, Ergebnis + Gesamtzahl":
        return flag(
            event == combo[1] and ((x + y > float(combo[3])) == (combo[2] == "Ü"))
        )
    handicap = re.fullmatch(
        r"Handicap ([12]) ([+-]?\d+\.5) \+ G([UÜ]) (\d+\.5)", selection
    )
    if handicap and name == f"Handicap {handicap[1]} + Gesamtzahl":
        diff = x - y if handicap[1] == "1" else y - x
        return flag(
            diff + float(handicap[2]) > 0
            and ((x + y > float(handicap[4])) == (handicap[3] == "Ü"))
        )
    team = re.fullmatch(
        r"S([12]) und Gesamtzahl(?: \1)? (Über|Unter) (\d+\.5) - Ja", selection
    )
    if team and name == f"S{team[1]} + Gesamtzahl {team[1]}":
        points = x if team[1] == "1" else y
        return flag(
            event == team[1] and ((points > float(team[3])) == (team[2] == "Über"))
        )
    return None


def read_server():
    # Run as stdin under python -I -B, without changing the live checkout.
    app = Path("/opt/betboy/app")
    path = app / "runtime_state" / "sports_completed_history.db"
    if not path.is_file():
        raise ValueError("production result history missing")
    sys.path.insert(0, str(app))
    from scanners.basketball_periods import read_periods

    cutoff = datetime.now(timezone.utc)
    print(json.dumps(aggregate(read_periods(path, cutoff), cutoff)))


def export(folder, rows, summary):
    result = [s for r in rows if (s := measure(r, summary)) is not None]
    return write_sections(folder, result, summary)


def write_sections(folder, result, summary):
    from .report import md, write_csv

    lines = [
        "# Basketball · Abrechnung nach Vierteln und Halbzeiten",
        "",
        f"API-Basketball · Stand {summary['as_of']}. Nur vollständige reguläre Viertel. "
        "Verlängerungen sind beim Endabgleich enthalten, nicht in den Vierteln oder der zweiten Hälfte.",
        "",
        "Angebotsstichprobe vom 28.12.2026. Heim und Gast sind Rollen in den jeweiligen Ligaspielen, "
        "nicht die Ergebnisse der beiden im Angebot genannten Mannschaften. Keine Tipps, "
        "keine Rendite und keine unabhängige Modellprüfung.",
        "",
        "| Liga | UTC-Spieltage | Spiele | Titel | Auswahlen |",
        "|---|---:|---:|---:|---:|",
    ]
    if len({s["Quelle"] for s in result}) != len(result):
        raise ValueError("duplicate offering")
    for league in ("NBA", "Euroleague"):
        days = summary["days"].get(league, {})
        n = summary["games"].get(league, 0)
        if sum(days.values()) != n or any(v <= 0 for v in days.values()):
            raise ValueError("mismatched number of days/games")
        portion = [s for s in result if s["Liga"] == league]
        lines.append(
            f"| {league} | {len(days)} | {n} | {len({s['ID'] for s in portion})} | {len(portion)} |"
        )
    lines.extend(
        [
            "",
            "[Alle abgerechneten Abschnittslinien](Abschnitte.csv)"
            if result
            else "Keine auswertbaren Linien.",
            "",
            "W = gewonnen, P = Einsatz zurück, L = verloren. Anteil = W / (W + L); Werte 0 bis 1. "
            "Je Linie Wilson 95 % als Orientierung; Spieltagsabhängigkeit nicht korrigiert. "
            "Linien auf denselben Spielen nicht addieren. Abschnittsstände belegen weder einzelne Würfe "
            "noch Punktereihenfolgen oder Spieleraktionen. Regeln ohne eindeutige Auslegung bleiben offen.",
        ]
    )
    folder.mkdir(parents=True, exist_ok=False)
    if result:
        write_csv(folder / "Abschnitte.csv", result)
    md(folder / "Basketball.md", lines)
    return len({s["ID"] for s in result}), len(result)


def local(root, folder):
    from .catalogue import records
    from .report import check_inputs, PINS

    check_inputs(root, PINS)
    archive = records(root / "wettarten-nachpruefung-20261230" / "Auswahlen.csv")
    print(export(folder, archive, json.load(sys.stdin)))


if __name__ == "__main__":
    if sys.argv[1:] == ["--server"]:
        read_server()
    elif len(sys.argv) == 3:
        local(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        raise SystemExit(
            "Use --server on stdin, or -m scripts.market_lab.basket_sections ARCHIVE OUTPUT"
        )
