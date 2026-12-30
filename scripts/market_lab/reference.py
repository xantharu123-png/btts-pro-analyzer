"""Compile a private, price-blind input for the scheduled research job."""

import gzip
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

from .catalogue import PARTS, STATUS, bind, records
from .hockey import replay
from .panels import team_panels, set_panels
from .report import PINS, check_inputs

LINE = (
    "Sport",
    "Paket",
    "ID",
    "Titel",
    "Auswahl",
    "Quelle",
    "Status",
    "Zählung",
    "Archiv",
    "Zeitfenster",
    "Zählbare Fälle",
    *PARTS,
    "Unbestimmt",
    "A W/HW/P/HL/L",
    "B W/HW/P/HL/L",
    "Fehlt / Vorbehalt",
    "Ursprünglicher Grund",
    "Beleg",
)
HISTORY = ("Quelle", "Status", "Regel", "QuelleDaten", "Zeitraum", *PARTS, "Fehlt")
BOARD = (
    "Sport",
    "Paket",
    "ID",
    "Titel",
    "Auswahlen",
    "Stufe",
    "Hauptgrund heute",
    *STATUS,
)
LINK = (
    "id",
    "gruppe",
    "wahl",
    "status",
    "periode",
    "komplement",
    "markt",
    "auswahl",
    "linie",
    "basis",
)


def project(rows, fields):
    return [{k: r.get(k, "") for k in fields} for r in rows]


def write(path, frames):
    with (
        path.open("xb") as stream,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=stream, mtime=0, compresslevel=5
        ) as compressed,
    ):
        for data in frames:
            compressed.write(
                json.dumps(
                    data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
                ).encode()
                + b"\n"
            )
    return sha256(path.read_bytes()).hexdigest()


def read(path, expected):
    if path.is_symlink() or path.stat().st_size > 16 * 1024**2:
        raise ValueError("invalid catalogue path or size")
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError("unrecognized catalogue")
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as src:
        for frame in src:
            yield json.loads(frame)


def control(name, rows):
    if name in {"football", "team"}:
        football = name == "football"
        meta = ("basis", "periode", "n") if football else ("liga", "offen", "spiele")
        prefix = ("", "nov_", "dez_") if football else ("", "a_", "b_")
        outcomes = (
            ("sieg", "halbsieg", "push", "halbverlust", "verlust")
            if football
            else ("gewonnen", "halbgewonnen", "push", "halbverloren", "verloren")
        )
        fields = (
            "sport",
            "wertung",
            "markt",
            "auswahl",
            "linie",
            *meta,
            *(p + k for p in prefix for k in outcomes),
        )
    else:
        fields = (
            "Sport",
            "Format",
            "Gruppe",
            "Phase",
            "Bezug",
            "Abschnitt",
            "Markt",
            "Seite",
            "Linie",
            "Auswahl",
            "n",
            "gewonnen",
            "verloren",
            "Push",
        )
        rows = (r for r in rows if r["Phase"] in ("früh", "spät"))
    return name, fields, [[r[k] for k in fields] for r in rows]


def panel_rows(frames):
    for name, fields, data in frames:
        rows = (dict(zip(fields, values, strict=True)) for values in data)
        if name in ("football", "team"):
            yield from team_panels(rows, football=name == "football")
        else:
            yield from set_panels(rows)


def positions(source):
    rows = project(source, LINE)
    for dest, r in zip(rows, source, strict=True):
        dest["Partie"] = r["Partie"] if r["Sport"] == "Basketball" else ""
    return rows


def build(root):
    """Local only. None of the historical executable adapters are shipped."""
    check_inputs(root, PINS)
    raw = root / "wettarten-nachpruefung-20261230"
    old = root / "wettarten-audit-20261229"
    v = root / "spinbetter-20261228/vollkatalog"
    source = list(records(raw / "Auswahlen.csv"))
    bind(records(old / "Positionen.csv"), source)
    splits = replay(root, source, conditional=True)
    yield dict(
        titles=project(records(raw / "Titel.csv"), BOARD),
        positions=positions(source),
        splits=splits,
        history=project(records(raw / "sets/neu.csv"), HISTORY),
        variants=project(records(raw / "basket/neu.csv"), HISTORY),
        crosswalk=project(records(v / "fussball-zuordnung.csv"), LINK),
    )
    del source
    yield control("football", records(v / "fussball-maerkte.csv"))
    yield control("team", records(v / "team-maerkte.csv"))
    for file in ("volleyball", "esport", "tennis", "cricket"):
        yield control(file, records(v / f"sets-{file}.csv"))


if __name__ == "__main__":
    print(write(Path(sys.argv[2]), build(Path(sys.argv[1]))))
