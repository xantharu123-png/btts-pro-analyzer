"""Archived, network-free BetBoy audit. Nothing here publishes or stores a tip."""

from argparse import ArgumentParser
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("report", choices=("combos", "segments", "handball", "pages"))
    parser.add_argument("--runtime-dir", type=Path, required=True)
    parser.add_argument("--from-day", required=True)
    parser.add_argument("--through-day", required=True)
    parser.add_argument("--test-from", help="First held-out day; only for combos")
    parser.add_argument("--as-of", help="Timezone-aware observation cutoff")
    parser.add_argument("--approved-artifact", action="store_true",
                        help="Print the full publication artifact only if the holdout passed")
    args = parser.parse_args(argv)
    if (args.report == "combos") != bool(args.test_from):
        parser.error("--test-from is required for combos only")
    if args.approved_artifact and args.report != "combos":
        parser.error("--approved-artifact is only for combos")
    root = args.runtime_dir
    history, evidence = root / "consumer_tips.db", root / "forecast_evidence.db"
    try:
        cutoff = datetime.fromisoformat(args.as_of) if args.as_of else None
        if cutoff is not None and cutoff.utcoffset() is None:
            raise ValueError("--as-of needs a timezone")
        if args.report == "combos":
            from daily_accumulator_reliability_review import build_reliability_review
            data = build_reliability_review(history, evidence, root / "daily_accumulators.db",
                train_from=args.from_day, test_from=args.test_from, test_through=args.through_day, as_of=cutoff)
            if args.approved_artifact:
                if data["holdout"]["activation_eligible"] is not True:
                    raise ValueError("held-out results did not approve a publication artifact")
            else:
                data.pop("fit")
        elif args.report == "pages":
            from sport_page_report import report
            data = report(root, args.from_day, args.through_day, cutoff)
        elif args.report == "handball":
            from handball_display_history import build_handball_display_performance
            data = build_handball_display_performance(history, directory=root,
                from_day=args.from_day, through_day=args.through_day, as_of=cutoff)
        else:
            from wettfinder_segment_performance import build_segment_performance
            data = build_segment_performance(history, evidence, from_day=args.from_day,
                through_day=args.through_day, as_of=cutoff, football_pairs_db=root / "football_form_comparison.db")
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
