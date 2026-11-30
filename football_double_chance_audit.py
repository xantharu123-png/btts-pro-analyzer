"""Read-only review of the excluded outcome on archived public double chance selections."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import json
from math import fsum, sqrt
from pathlib import Path

from consumer_tip_performance import WETTFINDER_SURFACES, build_consumer_tip_performance_report
from football_form_comparison import MAX_PAIRS, _check_schema, _open, _path, _verify_stored_row
from selection_performance import _utc


_CONTRACT = {"DC_1X": ("1X", "away"), "DC_X2": ("X2", "home"), "DC_12": ("12", "draw")}


def _league_index(path, targets, cutoff):
    """Use native schedule metadata only; the form arm's prediction and final never score a ticket."""
    index = defaultdict(list)
    if not targets or (path := _path(path)) is None:
        return index
    with closing(_open(path, "ro")) as connection:
        connection.execute("BEGIN")
        _check_schema(connection)
        fixtures = sorted({key[0] for key in targets})
        total = 0
        for left in range(0, len(fixtures), 500):
            ids = fixtures[left:left+500]
            params = ",".join("?" for _ in ids)
            rows = connection.execute(f"SELECT * FROM form_pairs WHERE fixture_id IN ({params}) LIMIT ?",
                                      (*ids, MAX_PAIRS-total+1))
            for pair in rows:
                total += 1
                if total > MAX_PAIRS:
                    raise ValueError("archive fixture binding exceeds read limit")
                key = pair[0], pair[2], pair[3], pair[4]
                if key not in targets:
                    continue
                _verify_stored_row(pair)
                if _utc(pair[14]) <= cutoff:
                    index[key].append((pair[1], _utc(pair[5])))
    return index


def _summarize(rows, key, league=None):
    losses = sum(row["status"] == "LOSS" for row in rows)
    n = len(rows)
    rate = losses/n
    expected = fsum(1 - row["probability"] for row in rows)
    z = 1.959963984540054
    denominator = 1 + z*z/n
    center = (rate + z*z/(2*n))/denominator
    width = z*sqrt((rate*(1-rate) + z*z/(4*n))/n)/denominator
    market, excluded = _CONTRACT[key]
    return dict(league_id=league, market=market, excluded_outcome=excluded,
                settled=n, wins=n-losses, losses=losses,
                observed_excluded=losses, expected_excluded=expected,
                observed_excluded_rate=rate, expected_excluded_rate=expected/n,
                observed_excluded_wilson95=(max(0., center-width), min(1., center+width)),
                observed_minus_expected_pp=100*(losses-expected)/n)


def build_report(history_db, forecast_db, form_db, *, from_day, through_day, as_of=None,
                 surface=WETTFINDER_SURFACES[0]):
    if surface not in WETTFINDER_SURFACES:
        raise ValueError("use exactly one archived Wettfinder surface")
    cutoff = _utc(as_of or datetime.now(timezone.utc))
    report = build_consumer_tip_performance_report(history_db, forecast_db, surface=surface,
        from_day=from_day, through_day=through_day, as_of=cutoff)
    candidates = [row for row in report["matchday"]["all_distinct_markets"]["rows"]
                  if row["sport"] == "football" and row["market_key"] in _CONTRACT]
    coverage = dict(archived=len(candidates), settled=0, settled_league_bound=0, open=0, void=0, unmatched=0)
    by_market, by_league, gaps, unscored = defaultdict(list), defaultdict(list), Counter(), Counter()
    league_index = _league_index(form_db, {tuple(row["football_fixture"]) for row in candidates
                       if row["status"] in {"WIN", "LOSS"} and "football_fixture" in row}, cutoff)
    for row in candidates:
        key, status = row["market_key"], row["status"]
        if row["selection"] != _CONTRACT[key][0] or status == "UNMATCHED":
            coverage["unmatched"] += 1
            unscored["selection_market_mismatch" if row["selection"] != _CONTRACT[key][0] else row["reason"]] += 1
        elif status in {"UNRESOLVED", "VOID"}:
            coverage["open" if status == "UNRESOLVED" else "void"] += 1
        else:
            coverage["settled"] += 1
            by_market[key].append(row)
            captured = _utc(row["first_observed_at"])
            identity = row.get("football_fixture")
            leagues = {league for league, schedule_time in league_index.get(tuple(identity or ()), ())
                       if schedule_time <= captured}
            if len(leagues) != 1:
                reason = ("missing_exact_native_fixture" if not identity else
                          "conflicting_league_bindings" if leagues else "no_exact_league_binding")
                gaps[reason] += 1
                continue
            coverage["settled_league_bound"] += 1
            by_league[next(iter(leagues)), key].append(row)
    return dict(surface=surface, from_day=from_day, through_day=through_day, as_of=cutoff.isoformat(),
                coverage=coverage, by_market=[_summarize(rows, key) for key, rows in sorted(by_market.items())],
                by_league_market=[_summarize(rows, key, league) for (league, key), rows in sorted(by_league.items())],
                league_gaps=dict(gaps), unscored_gaps=dict(unscored), limitations=[
                    "Only the first archived exact market receipt and its verified settlement are used.",
                    "The form ledger supplies pre-publication schedule identity for league attribution only.",
                    "A loss identifies the excluded outcome; a win does not distinguish its two covered outcomes.",
                    "Wilson intervals describe each observed market rate under an independence assumption; "
                    "do not pool multiple markets of one match, infer model bias from small cells, or infer profit.",
                ])


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--from-day", required=True)
    parser.add_argument("--through-day", required=True)
    parser.add_argument("--as-of")
    opts = parser.parse_args(argv)
    p = opts.directory
    print(json.dumps(build_report(p/"consumer_tips.db", p/"forecast_evidence.db", p/"football_form_comparison.db",
          from_day=opts.from_day, through_day=opts.through_day, as_of=opts.as_of), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
