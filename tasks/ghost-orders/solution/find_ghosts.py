"""Print the web orders of a day whose confirmation page was never sent whole to a customer.

    python3 find_ghosts.py /app/days/2026-11-27

nginx knows when a page was sent and how big it was, but not which order was on it.
The checkout servers know the order, but not what happened to the page. Nothing links
the two logs, so I match every page with the line that its server wrote at that moment.
For this I need to know how wrong the clock of the server was at every moment.
"""

import re
import sqlite3
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from statistics import linear_regression, median

SERVERS = {"10.0.4.11:8000": "app1", "10.0.4.12:8000": "app2", "10.0.4.13:8000": "app3"}

NEAR = 20  # milliseconds between a line and its page when the clock is known
SOON = 1200  # normally a page is ready this soon after the second its order was saved in
LATE = 14_000  # it can take longer, but gunicorn kills a worker after 12 or 13 seconds
FASTEST = 0.1  # a clock that is corrected without a jump gains or loses less than this
AHEAD = 30  # how many pages have to agree when I look for the clock
RECENT = 12  # how many matched pages say what the clock does now

VISIT = re.compile(
    r'\S+ (?P<end>[\d.]+) "POST /checkout [^"]*" (?P<status>\d+) (?P<size>\d+) '
    r'rt=(?P<total>[\d.]+) done=\S* up="(?P<servers>[^"]*)" ust="[^"]*" '
    r'uct="[^"]*" uht="(?P<headers>[^"]*)" urt="(?P<times>[^"]*)"'
)
LINE = re.compile(r"(?P<time>\S+ \S+) \[\d+\] \w+ cart=(?P<cart>\d+) (?P<text>.*)status=(?P<status>\d+)")


@dataclass
class Line:
    place: int  # in the log, because the time can jump back but the order is right
    time: int  # on the clock of the server that wrote it
    status: int
    cart: int
    order: int | None  # a page that shows an older order doesn't write its number
    saved: int | None  # when the database saved this order, in whole seconds


@dataclass
class Page:
    ready: int  # when it started to arrive, on the clock of nginx
    status: int
    size: int
    line: Line | None = None


def milliseconds(text):
    return round(float(text) * 1000)


def moment(text, form):
    return round(datetime.strptime(text, form).replace(tzinfo=timezone.utc).timestamp() * 1000)


class Shop:
    """What the database knows."""

    def __init__(self, folder):
        self.database = sqlite3.connect(folder / "shop.db")
        self.open, self.saved, self.carts = [], {}, defaultdict(list)
        for order, cart, channel, status, created in self.database.execute(
            "SELECT id, cart_id, channel, status, created_at FROM orders ORDER BY id"
        ):
            self.saved[order] = moment(created, "%Y-%m-%d %H:%M:%S")
            self.carts[cart].append(order)
            if channel == "web" and status == "paid":
                self.open.append(order)
        self.items = dict(self.database.execute(
            "SELECT order_id, count(*) FROM order_items GROUP BY order_id"
        ))

    def order_on(self, page):
        """A page with status 200 shows the newest order that the cart had at that moment."""
        if page.line.order is not None:
            return page.line.order
        return max(order for order in self.carts[page.line.cart] if self.saved[order] <= page.ready)


def read_pages(folder):
    """The pages that nginx got from each server, in the order it got them.

    Buffering is off, so the response time has the download in it. The header time doesn't.
    """
    pages = defaultdict(list)
    for text in (folder / "access.log").open():
        if not (visit := VISIT.match(text)) or visit["headers"].endswith("-"):
            continue
        before = sum(milliseconds(took) for took in visit["times"].split(", ")[:-1])
        header = milliseconds(visit["headers"].split(", ")[-1])
        start = milliseconds(visit["end"]) - milliseconds(visit["total"])
        server = SERVERS[visit["servers"].split(", ")[-1]]
        pages[server].append(Page(start + before + header, int(visit["status"]), int(visit["size"])))
    for group in pages.values():
        group.sort(key=lambda page: page.ready)
    return pages


class Log:
    """The checkouts in the log of one server."""

    def __init__(self, path, shop):
        self.by_time, self.by_saved = defaultdict(list), defaultdict(list)
        for place, text in enumerate(path.open()):
            if line := LINE.match(text):
                order = re.search(r"order=(\d+)", line["text"])
                order = int(order[1]) if order else None
                time = moment(line["time"], "%Y-%m-%d %H:%M:%S,%f")
                line = Line(place, time, int(line["status"]), int(line["cart"]), order, shop.saved.get(order))
                self.by_time[line.status].append(line)
                if order:
                    self.by_saved[line.status].append(line)
        for lines in self.by_time.values():
            lines.sort(key=lambda line: line.time)
        for lines in self.by_saved.values():
            lines.sort(key=lambda line: line.saved)

    def line_at(self, error, page, after):
        """The line of a page when the clock has this error, after this place in the log."""
        lines, time = self.by_time[page.status], page.ready + error
        first = bisect_left(lines, time - NEAR, key=lambda line: line.time)
        last = bisect_right(lines, time + NEAR, key=lambda line: line.time)
        near = [
            line for line in lines[first:last]
            if line.place > after and (not line.saved or 0 <= page.ready - line.saved < LATE)
        ]
        return min(near, key=lambda line: abs(line.time - time), default=None)

    def just_saved(self, page, after):
        """The lines whose order was saved just before this page."""
        lines = self.by_saved[page.status]
        first = bisect_left(lines, page.ready - SOON, key=lambda line: line.saved)
        last = bisect_right(lines, page.ready, key=lambda line: line.saved)
        return [line for line in lines[first:last] if line.place > after]


def find_clock(pages, log, after):
    """The lines of the next pages, for the clock error that explains the most of them in a row.

    Between two corrections the error changes at a constant speed, so two pages with the
    right lines are enough to know it. The clock of the database says which lines to try.
    """
    tries = [(page.ready, line.time - page.ready) for page in pages for line in log.just_saved(page, after)]
    best = []
    for (early, first), (late, second) in combinations(tries, 2):
        if late == early or abs(second - first) > (late - early) * FASTEST:
            continue
        speed, place, found = (second - first) / (late - early), after, []
        for page in pages:
            line = log.line_at(first + (page.ready - early) * speed, page, place)
            if line is None:
                break
            found.append(line)
            place = line.place
        best = max(best, found, key=len)
    return best


def match(pages, log):
    """Follow the clock of a server from page to page and give each one its line.

    Every page has a line. So when there is none where the clock says, somebody changed
    the clock and I have to find it again.
    """
    known = []  # the pages that already have a line, since the last change of the clock
    after, i = -1, 0
    while i < len(pages):
        line = None
        if known:
            recent = known[-RECENT:]
            _, error = linear_regression(
                [page.ready - pages[i].ready for page in recent],
                [page.line.time - page.ready for page in recent],
            )
            line = log.line_at(error, pages[i], after)
        if line:
            found = [line]
        else:
            known = []
            found = find_clock(pages[i:i + AHEAD], log, after)
            if len(found) < 2:
                sys.exit(f"no line fits the page of {pages[i].ready}")
        for line in found:
            pages[i].line = line
            known.append(pages[i])
            i += 1
        after = found[-1].place


def seen_orders(pages, shop):
    """The orders whose page was sent whole.

    When a worker is killed in the middle of a page, its connection just closes. In HTTP/1.0
    without a length this looks like the normal end, so nginx still writes 200 or 201 and OK.
    The size gives it away, because pages with the same number of items are nearly equal.
    """
    shown = [(shop.order_on(page), page.size) for page in pages if page.status in (200, 201)]
    sizes = defaultdict(list)
    for order, size in shown:
        sizes[shop.items[order]].append(size)
    usual = {items: median(group) for items, group in sizes.items()}
    return {order for order, size in shown if size > usual[shop.items[order]] * 0.9}


def main(folder):
    shop, everything = Shop(folder), []
    for server, pages in read_pages(folder).items():
        match(pages, Log(folder / f"{server}.log", shop))
        everything += pages
    seen = seen_orders(everything, shop)
    # Start from the database, because some orders are in no log at all.
    for order in shop.open:
        if order not in seen:
            print(order)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
