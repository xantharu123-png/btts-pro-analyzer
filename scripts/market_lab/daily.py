"""Private market research after daily publication. No provider or tip pipeline."""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
import gzip
import io
from itertools import chain
import json
import os
import shutil
import subprocess
import sys
import time

from runtime_paths import (
    atomic_write_bytes,
    PROJECT_ROOT,
    RUNTIME_STATE_DIR,
    RUNTIME_REPORT_DIR,
)

from . import basket_sections, catalogue, limits, report, receipts, reference

PIN = "dc8a100fb22fc2b0a20466486e8a4c713d0a09a8489b4d9f3b1abe0d5cad078a"
INPUT = "market-research-" + PIN[:12] + ".jsonl.gz"
OUTPUT = "market_lab_latest.json.gz"
CONTROL_COUNTS = Counter(
    {
        "Volleyball": 64393,
        "Fußball": 31323,
        "Tennis": 19252,
        "Basketball": 9806,
        "Handball": 3794,
        "Eishockey": 2507,
        "E-Sport": 1168,
        "Cricket": 57,
    }
)


def basketball(state, at):
    from scanners.basketball_periods import read_periods

    path = state / "sports_completed_history.db"
    if not path.is_file():
        raise FileNotFoundError(path)
    return basket_sections.aggregate(read_periods(path, at), at)


def separate_sources(state, at):
    """Native cohorts have different terms and periods; never add to receipts."""
    from handball_lines import read_line_comparison
    import nhl_market_review
    from scripts.market_followup import volleyball_summary
    from volleyball_history import performance, set_handicap_review
    from handball_pilot import home_archive

    first, _, end, _ = receipts.window(at.isoformat())
    last = date.fromisoformat(end) - timedelta(days=1)
    path = state / "volleyball_offers.json"
    volley = {"status": "missing"}
    if path.is_file():
        try:
            rows = performance(path, date.fromisoformat(first), last, at)
            volley = dict(first=first, through=last.isoformat(), markets=volleyball_summary(rows))
            volley["set_handicap_prices"] = set_handicap_review(path, date.fromisoformat(first), last, at)
        except (ValueError, TypeError, KeyError, OSError, OverflowError):
            volley["set_handicap_prices"] = {"status": "invalid"}
            if "markets" not in volley:
                volley["status"] = "invalid"
    handball = read_line_comparison(directory=state, as_of=at)
    hockey = (
        nhl_market_review.report(state, at)
        if (state / nhl_market_review.DB).is_file()
        else {"status": "missing"}
    )
    return dict(volleyball=volley, handball_season=handball,
                handball_home=home_archive(state, at), nhl=hockey)


def encode(obj):
    return json.dumps(
        obj, allow_nan=False, ensure_ascii=False, separators=(",", ":")
    ).encode()


def publish(state, folder, at):
    """Stream control cells; keep only a single complete and private generation."""
    frames = reference.read(state / INPUT, PIN)
    frozen = next(frames)
    payload = io.BytesIO()
    counts = Counter()
    with gzip.GzipFile(fileobj=payload, mode="wb", mtime=0, compresslevel=3) as out:
        out.write(b'{"controls":[')
        for idx, item in enumerate(reference.panel_rows(frames)):
            counts[item["Sport"]] += 1
            if idx:
                out.write(b",")
            out.write(encode(item))
        if counts != CONTROL_COUNTS:
            raise ValueError("incomplete or changed control panel")
        out.write(b"]")
        data = analyse(
            frozen, basketball(state, at), at, state / "forecast_evidence.db"
        )
        del frozen
        data["independent"] = separate_sources(state, at)
        data.update(
            as_of=at.isoformat(), catalogue_sha256=PIN, control_counts=counts, schema=1
        )
        for key, value in data.items():
            out.write(b"," + encode(key) + b":" + encode(value))
        out.write(b"}")
    summary = dict(
        status="ok",
        as_of=at.isoformat(),
        titles=len(data["titles"]),
        lines=len(data["lines"]),
        sports=len(data["coverage"]),
        controls=sum(counts.values()),
        settled=data["receipts"]["settled"],
        priced=data["receipts"]["priced"],
    )
    atomic_write_bytes(folder / OUTPUT, payload.getvalue())
    return summary


def analyse(frozen, periods, now, evidence):
    """Freeze historical decisions first. Real BetBoy receipts stay a separate cohort."""
    positions = frozen["positions"]
    lines, titles = catalogue.review(
        frozen["titles"], positions, history=frozen["history"], splits=frozen["splits"]
    )
    coverage = report.coverage(lines, titles)
    items, scenarios, changes = limits.compare(
        positions, chain(frozen["history"], frozen["variants"]), frozen["splits"]
    )
    sections = [
        s for r in positions if (s := basket_sections.measure(r, periods)) is not None
    ]
    table, _, _ = report.classify(frozen["titles"], items, sections)
    for row in titles:
        row.update(report.research(row))
    queue = report.queue(titles)
    # Never feed a receipt, price or subsequent result back into this selection.
    data = receipts.read_archive(evidence, receipts.window(now.isoformat()))
    report.validate(data)
    links = report.contracts(lines, frozen["crosswalk"], data)
    return dict(
        coverage=coverage,
        titles=table,
        questions=titles,
        lines=lines,
        limits=items,
        scenarios=scenarios,
        changes=changes,
        basketball_games=periods["games"],
        sections=sections,
        queue=queue,
        receipts=data,
        contracts=links,
        discoveries=report.discoveries(data["markets"]),
    )


def scheduled(deadline):
    """Non-fatal, bounded, single child after the daily publication lock."""
    invocation = os.environ.get("INVOCATION_ID")
    if not invocation:
        return {"status": "not_scheduled"}
    if not (RUNTIME_STATE_DIR / INPUT).is_file():
        return {"status": "missing_reference"}
    if shutil.disk_usage(RUNTIME_STATE_DIR).free < 5 * 1024**3:
        return {"status": "skipped_disk_low"}
    budget = min(240, int(deadline - time.monotonic()))
    if budget < 30:
        return {"status": "skipped_service_deadline"}
    env = {
        "INVOCATION_ID": invocation,
        "BETBOY_RUNTIME_STATE_DIR": str(RUNTIME_STATE_DIR),
        "BETBOY_REPORT_DIR": str(RUNTIME_REPORT_DIR),
        "LANG": "C.UTF-8",
        "OPENBLAS_NUM_THREADS": "1",
    }
    try:
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "scripts.market_lab.daily", "--scheduled"],
            env=env,
            cwd=PROJECT_ROOT,
            capture_output=True,
            timeout=budget,
            check=False,
            text=True,
            encoding="utf-8",
        )
    except subprocess.TimeoutExpired:
        return {"status": "timed_out"}
    if proc.returncode:
        return {"status": "worker_failed", "returncode": proc.returncode}
    return json.loads(proc.stdout)


def main():
    if sys.argv[1:] != ["--scheduled"] or not os.environ.get("INVOCATION_ID"):
        return 2
    if sys.platform == "linux":
        import resource

        os.nice(12)
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = 1024**3
        if soft == resource.RLIM_INFINITY or soft > limit:
            resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
    try:
        result = publish(RUNTIME_STATE_DIR, RUNTIME_REPORT_DIR, datetime.now(UTC))
    except Exception as exc:
        result = {"status": "unavailable", "error_type": type(exc).__name__}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
