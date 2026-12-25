"""Eleven scripts that get this wrong. Each one sounds right and prints a clean list.

run_checks.py gives them to the real tests, one after another in the place of
/app/find_ghosts.py. This runs one of them on one day:

    python3 wrong_answers.py believe_nginx /app/days/2026-11-27
"""

import sys
from bisect import bisect_left
from collections import defaultdict
from pathlib import Path
from statistics import median

sys.path.insert(0, "/solution")
import find_ghosts as solution

PHOTO = 408_000  # about how many bytes a photo has


def everything_except(seen, shop):
    return [order for order in shop.open if order not in seen]


# This one looks only at the database.


def same_customer_same_total(folder, shop):
    """Two orders of one customer with one total in ten minutes are the same order."""
    last, cancel = {}, []
    for order, customer, total in shop.database.execute(
        "SELECT id, customer_id, total_cents FROM orders WHERE channel = 'web' AND status = 'paid' ORDER BY id"
    ):
        if shop.saved[order] - last.get((customer, total), 0) <= 600_000:
            cancel.append(order)
        last[customer, total] = shop.saved[order]
    return cancel


# This one looks only at the logs of the checkout servers.


def believe_the_servers(folder, shop):
    """The server wrote 201, so the customer got the page."""
    seen = set()
    for server in solution.SERVERS.values():
        seen |= {line.order for line in solution.Log(folder / f"{server}.log", shop).by_time[201]}
    return everything_except(seen, shop)


# These match a page with the line that has the closest time.


def closest(folder, shop, error_at):
    """error_at makes the function that says how wrong a clock is at a moment."""
    everything = []
    for server, pages in solution.read_pages(folder).items():
        log = solution.Log(folder / f"{server}.log", shop)
        error = error_at(log)
        for page in pages:
            lines, time = log.by_time[page.status], page.ready + error(page.ready)
            place = bisect_left(lines, time, key=lambda line: line.time)
            page.line = min(lines[max(place - 1, 0):place + 1], key=lambda line: abs(line.time - time))
        known = [page for page in pages if page.line.order or any(
            shop.saved[order] <= page.ready for order in shop.carts[page.line.cart]
        )]
        everything += known
    return everything_except(solution.seen_orders(everything, shop), shop)


def believe_the_clocks(folder, shop):
    """All the servers write the right time."""
    return closest(folder, shop, lambda log: lambda moment: 0)


def forget_the_clocks(folder, shop):
    """The database has the right time and the size says how many items there are, so this is enough."""
    everything = []
    for server, pages in solution.read_pages(folder).items():
        log, used = solution.Log(folder / f"{server}.log", shop), set()
        for page in pages:
            lines = log.just_saved(page, -1) or log.possible(log.by_time[page.status], page, -1)
            items = round(page.size / PHOTO) - 3
            lines = [line for line in lines if line.place not in used] or lines
            lines = [line for line in lines if shop.items.get(line.order, items) == items] or lines
            if lines:
                page.line = lines[0]
                used.add(page.line.place)
                everything.append(page)
    return everything_except(solution.seen_orders(everything, shop), shop)


def usual_error(lines):
    """A line is written about 0.6 seconds after the whole second in the database."""
    return median(line.time - line.saved for line in lines) - 600


def one_error_for_each_clock(folder, shop):
    """The clocks are wrong, but always by the same amount."""

    def error_at(log):
        error = usual_error(log.by_saved[201])
        return lambda moment: error

    return closest(folder, shop, error_at)


def one_error_for_each_quarter(folder, shop):
    """The clocks change, but not in a quarter of an hour."""

    def error_at(log):
        quarters = defaultdict(list)
        for line in log.by_saved[201]:
            quarters[line.saved // 900_000].append(line)
        errors = {quarter: usual_error(lines) for quarter, lines in quarters.items()}
        return lambda moment: errors.get(moment // 900_000, 0)

    return closest(folder, shop, error_at)


# These are the reference solution with one thing missed.


def matched_pages(folder, shop):
    everything = []
    for server, pages in solution.read_pages(folder).items():
        solution.match(pages, solution.Log(folder / f"{server}.log", shop))
        everything += pages
    return everything


def forget_the_cut_pages(folder, shop):
    """nginx wrote 200 or 201, so the customer has the page."""
    pages = matched_pages(folder, shop)
    return everything_except({shop.order_on(page) for page in pages if page.status in (200, 201)}, shop)


def believe_nginx(folder, shop):
    """nginx wrote OK, so the page was whole."""
    solution.VISIT = solution.re.compile(solution.VISIT.pattern.replace(r"done=\S*", "done=OK"))
    ok = {(page.ready, page.status, page.size) for pages in solution.read_pages(folder).values() for page in pages}
    solution.VISIT = solution.re.compile(solution.VISIT.pattern.replace("done=OK", r"done=\S*"))
    pages = matched_pages(folder, shop)
    return everything_except({
        shop.order_on(page) for page in pages
        if page.status in (200, 201) and (page.ready, page.status, page.size) in ok
    }, shop)


def count_the_error_pages(folder, shop):
    """nginx sent the whole answer, so the customer knows about the order."""
    pages = matched_pages(folder, shop)
    errors = {page.line.order for page in pages if page.status == 500}
    return everything_except(solution.seen_orders(pages, shop) | errors, shop)


def show_the_first_order(folder, shop):
    """A page with status 200 shows the first order of the cart."""
    shop.order_on = lambda page: page.line.order or min(shop.carts[page.line.cart])
    return everything_except(solution.seen_orders(matched_pages(folder, shop), shop), shop)


def forget_the_database(folder, shop):
    """An order that is in no log doesn't exist."""
    written = set()
    for server in solution.SERVERS.values():
        for lines in solution.Log(folder / f"{server}.log", shop).by_saved.values():
            written |= {line.order for line in lines}
    seen = solution.seen_orders(matched_pages(folder, shop), shop)
    return [order for order in everything_except(seen, shop) if order in written]


WRONG_ANSWERS = [
    same_customer_same_total,
    believe_the_servers,
    forget_the_clocks,
    believe_the_clocks,
    one_error_for_each_clock,
    one_error_for_each_quarter,
    forget_the_cut_pages,
    believe_nginx,
    count_the_error_pages,
    show_the_first_order,
    forget_the_database,
]

if __name__ == "__main__":
    answer = next(answer for answer in WRONG_ANSWERS if answer.__name__ == sys.argv[1])
    day = Path(sys.argv[2])
    print(*answer(day, solution.Shop(day)), sep="\n")
