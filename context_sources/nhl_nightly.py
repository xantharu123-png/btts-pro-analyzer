"""One league-wide Puck Nightly bulletin (https://pucknightly.com/injuries).

Only count current club entries. Ignore the activity log, diagnoses, news,
and return estimates. Nothing from the page is executed or retained verbatim.
"""
from datetime import timedelta
from html.parser import HTMLParser
import re

from context_sources.nhl_reports import _CLUBS, EAST, PlayerWONError
from scanners.completed_history import utc_time

URL = "https://pucknightly.com/injuries"
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_OUT = {"ir", "out", "injured reserve", "suspension", "suspended"}


class _Sections(HTMLParser):
    """Split visible text at the site’s club headings, not at arbitrary team mentions."""

    def __init__(self):
        super().__init__()
        self.blocks = [([], [])]
        self.heading = False
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            return
        if tag in ("script", "style", "svg", "noscript", "template"):
            self.hidden = tag
        if tag == "h2":
            self.blocks.append(([], []))
            self.heading = True

    def handle_endtag(self, tag):
        if self.hidden == tag:
            self.hidden = None
        if not self.hidden and tag == "h2":
            self.heading = False

    def handle_data(self, data):
        part = " ".join(data.split())
        if part and not self.hidden:
            self.blocks[-1][0 if self.heading else 1].append(part)


def _checked(header, now):
    local = now.astimezone(EAST)
    checks = re.findall(r"All 32 teams\s*·\s*checked ([A-Z][a-z]{2}) (\d{1,2}), "
                        r"(1[0-2]|[1-9]):([0-5][0-9]) (AM|PM) ET", header)
    if len(checks) != 1:
        raise PlayerWONError("report_clock")
    month, day, hour, minute, period = checks[0]
    if month != _MONTHS[local.month-1] or int(day) != local.day:
        raise PlayerWONError("report_clock")
    issued = local.replace(hour=int(hour)%12 + 12*(period == "PM"), minute=int(minute),
                           second=0, microsecond=0)
    stamp = utc_time(issued)
    if not stamp <= now < stamp+timedelta(hours=3):
        raise PlayerWONError("report_clock")
    return stamp


def parse_bulletin(html, now):
    page = _Sections()
    page.feed(html)
    page.close()
    header = " ".join(page.blocks[0][1])
    totals = re.findall(r"\b([0-9]{1,4}) players on the report right now\b", header)
    if "NHL injury report" not in header or len(totals) != 1:
        raise PlayerWONError("report_shape")
    stamp = _checked(header, now)
    clubs = {name for _, name in _CLUBS.values()}
    counts = {}
    total = 0
    for heading, fields in page.blocks:
        club = " ".join(heading).replace("Montréal", "Montreal")
        if club not in clubs:
            continue
        if club in counts:
            raise PlayerWONError("team_identity")
        label = re.match(r"^(healthy|([1-9][0-9]?) out)\s*·\s*lines\b", " ".join(fields[:8]))
        if not label:
            raise PlayerWONError("team_summary")
        expected = int(label[2] or 0)
        total += expected
        # The headline includes day-to-day players. Only count explicit
        # status tags, never a mention of a player or injury in a note.
        listed = {}
        for idx, token in enumerate(fields):
            status = token.casefold()
            if status not in _OUT and status != "day-to-day":
                continue
            player = fields[idx-1].casefold()
            if not idx or player in listed or player == "lines":
                raise PlayerWONError("player_identity")
            listed[player] = status
        if len(listed) != expected or expected > 60:
            raise PlayerWONError("team_count")
        counts[club] = sum(status in _OUT for status in listed.values())
    if counts.keys() != clubs or total != int(totals[0]):
        raise PlayerWONError("report_count")
    return {"issued": stamp, "counts": counts}
