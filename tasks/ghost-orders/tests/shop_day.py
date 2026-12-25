"""Days in a shop that saves orders its customers never see.

This simulates the customers, nginx and three checkout servers for some days and writes
what the shop has left of each one: the nginx log, the log of every checkout server and
the orders database. The simulation knows which confirmation pages were sent whole, so
it also knows which orders have to be cancelled.

    python3 shop_day.py /app/days 2026-11-27

All times are whole milliseconds since midnight, on the clock of nginx and the database.
"""

import heapq
import itertools
import random
import sqlite3
import sys
import time
from bisect import bisect_left, insort
from calendar import timegm
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

# The same values as in nginx.conf and gunicorn.conf.py.
READ_TIMEOUT = 6000
TRIES = 2
WORKERS = 4
WORKER_TIMEOUT = 12_000
SERVERS = {"app1": "10.0.4.11:8000", "app2": "10.0.4.12:8000", "app3": "10.0.4.13:8000"}
CATALOG = ["10.0.4.31:8000", "10.0.4.32:8000"]
PRODUCTS = [f"{kind}-{number}" for kind in ("LAMP", "MUG", "RUG", "SOFA", "DESK") for number in range(100, 181)]

CARTS_PER_MINUTE = [1, 1, 0, 0, 0, 1, 1, 2, 3, 3, 4, 5, 5, 5, 4, 4, 5, 7, 20, 12, 30, 18, 6, 1]


def at(clock):
    hours, minutes, seconds = (int(part) for part in f"{clock}:00".split(":")[:3])
    return ((hours * 60 + minutes) * 60 + seconds) * 1000


@dataclass
class Slow:
    """One step of the checkout is slow for a while, on one server or on all of them."""

    step: str
    server: str | None
    begin: str
    end: str
    percent: int
    least: int
    most: int


# The clock of a server is a list of (from when, error in milliseconds, how fast it runs).
# The last number is in millionths, so 22 is about two seconds in a day.


def clock(error=3, fast=0):
    return [(0, error, fast)]


def set_right(error, when, fast=0):
    """Somebody sets the clock, and it jumps."""
    return [(0, error, fast), (at(when), 2, 0)]


def set_every_half_hour(fast):
    """The clock is bad, and from 08:00 a cron job sets it right again and again."""
    times = [0, *range(at("08:00"), at("24:00"), at("00:30"))]
    return [(since, 0, fast) for since in times]


def slowed_down(error, when):
    """The clock is corrected without a jump. It gains or loses a second in every twelve."""
    begin = at(when)
    return [(0, error, 0), (begin, error, -83_333 if error > 0 else 83_333), (begin + abs(error) * 12, 0, 0)]


@dataclass
class Plan:
    """What was special about a day."""

    seed: int
    slow: list
    clocks: dict
    restarts: dict = field(default_factory=dict)
    opens: dict = field(default_factory=dict)  # a server that is down until this time
    rush: str = "18:00"
    traffic: int = 100


DAYS = {
    # The day that is in the task.
    "2026-11-27": Plan(
        seed=1127,
        slow=[
            Slow("payment", "app2", "18:00", "18:10:20", 65, 2500, 14_000),
            Slow("receipt", "app2", "18:00", "18:10:20", 35, 1500, 6000),
            Slow("payment", None, "20:06", "20:25", 38, 2500, 11_000),
            Slow("receipt", "app3", "21:33", "21:37:10", 100, 5000, 26_000),
        ],
        restarts={"app2": "18:10:20", "app3": "21:37:10"},
        clocks={"app1": clock(), "app2": set_right(93_412, "20:17:26"), "app3": clock(41_730, 22)},
    ),
    # The other days are only in the tests.
    "2026-11-28": Plan(
        seed=1128,
        slow=[Slow("payment", None, "12:40", "13:25", 45, 3000, 12_000)],
        clocks={"app1": clock(), "app2": clock(), "app3": clock(43_632, 22)},
        rush="13:00",
    ),
    "2026-11-29": Plan(
        seed=1129,
        slow=[
            Slow("payment", "app3", "18:00", "18:14", 60, 2500, 14_000),
            Slow("receipt", "app1", "20:30", "20:36", 60, 3000, 12_000),
        ],
        clocks={"app1": clock(-1_640), "app2": clock(), "app3": slowed_down(45_533, "18:04")},
    ),
    "2026-11-30": Plan(
        seed=1130,
        slow=[
            Slow("payment", None, "18:00", "18:12", 24, 2500, 9000),
            Slow("receipt", "app1", "20:15", "20:27", 40, 2000, 9000),
        ],
        restarts={"app1": "20:27"},
        clocks={
            "app1": set_right(-187_250, "18:05:41"),
            "app2": clock(7_201_308, -31),
            "app3": slowed_down(-74_900, "20:11"),
        },
        traffic=140,
    ),
    "2026-12-04": Plan(
        seed=1204,
        slow=[Slow("payment", "app1", "20:00", "20:16", 60, 2500, 13_000)],
        restarts={"app1": "20:16"},
        clocks={
            "app1": [(0, 11_870, 0), (at("18:03:12"), -243_100, 0), (at("20:08:50"), 2, 0)],
            "app2": clock(-3_600_420, 14),
            "app3": clock(612, -18),
        },
    ),
    "2026-12-06": Plan(
        seed=1206,
        slow=[Slow("payment", None, "13:00", "15:00", 25, 2500, 11_000)],
        clocks={"app1": clock(-7_198_640, 35), "app2": slowed_down(33_700, "13:10"), "app3": clock(1_270)},
        rush="13:30",
        traffic=5,
    ),
    "2026-12-09": Plan(
        seed=1209,
        slow=[Slow("payment", None, "10:10", "10:50", 50, 2500, 12_000)],
        clocks={
            "app1": clock(-388),
            "app2": slowed_down(131_600, "10:05"),
            "app3": set_right(-840, "10:31"),
        },
        rush="10:15",
        traffic=60,
    ),
    "2026-12-11": Plan(
        seed=1211,
        slow=[
            Slow("payment", "app3", "18:00", "18:15", 55, 2500, 13_000),
            Slow("payment", None, "20:10", "20:30", 30, 2500, 10_000),
        ],
        restarts={"app3": "18:15"},
        clocks={
            "app1": set_every_half_hour(-410),
            "app2": clock(-26_310, 47),
            "app3": set_every_half_hour(380),
        },
        traffic=110,
    ),
    "2026-12-14": Plan(
        seed=1214,
        slow=[
            Slow("payment", "app1", "18:00", "18:20", 50, 2500, 12_000),
            Slow("receipt", "app3", "20:40", "20:50", 40, 2000, 9000),
        ],
        restarts={"app1": "18:20"},
        opens={"app2": "24:00", "app3": "17:42"},
        clocks={"app1": slowed_down(-55_900, "18:06"), "app2": clock(), "app3": set_right(18_420, "18:31", 90)},
        traffic=80,
    ),
    "2026-12-18": Plan(
        seed=1218,
        slow=[
            Slow("payment", "app2", "18:00", "18:11", 65, 2500, 14_000),
            Slow("payment", None, "20:05", "20:20", 38, 2500, 11_000),
        ],
        restarts={"app2": "18:11", "app3": "20:20"},
        clocks={
            "app1": slowed_down(64_330, "20:02:10"),
            "app2": slowed_down(-48_720, "20:03:55"),
            "app3": slowed_down(101_940, "18:01:20"),
        },
        traffic=130,
    ),
}


@dataclass
class Order:
    id: int
    customer: int
    cart: int | None
    channel: str
    items: list
    created: int
    status: str = "paid"
    saved_by: "Attempt | None" = None


@dataclass
class Cart:
    id: int
    customer: int
    items: list
    ip: str
    speed: int  # bytes that the customer can download in a second
    orders: list = field(default_factory=list)
    visits: int = 0
    shown: int = -10_000  # when an older order of this cart was last looked up


@dataclass
class Visit:
    """One POST /checkout of a customer."""

    cart: Cart
    start: int
    attempts: list = field(default_factory=list)
    status: int = 0
    sent: int = 0
    done: bool = False  # what nginx thinks about the page
    whole: bool = False  # what is true
    end: int = 0


@dataclass(eq=False)
class Attempt:
    """One checkout server that nginx sent a visit to."""

    visit: Visit
    server: "Server"
    start: int
    connected: bool = True
    waiting: bool = True  # nginx still waits for the answer
    pid: int = 0
    killed: bool = False
    order: Order | None = None
    status: str = "-"
    header: int | None = None  # after how long nginx got the start of the answer
    took: int = 0
    page: tuple | None = None  # when the page started, its size and how long it takes


@dataclass(eq=False)
class Server:
    name: str
    clock: list
    weight: int = 0
    state: str = "up"
    last_pid: int = 0
    master: int = 0
    idle: list = field(default_factory=list)  # the workers that have nothing to do
    queue: deque = field(default_factory=deque)
    running: list = field(default_factory=list)
    written: list = field(default_factory=list)
    lines: list = field(default_factory=list)

    def time(self, now):
        since, error, fast = next(part for part in reversed(self.clock) if part[0] <= now)
        return now + error + (now - since) * fast // 1_000_000


def seconds(ms):
    return "-" if ms is None else f"{ms // 1000}.{ms % 1000:03d}"


class Day:
    def __init__(self, date, plan=None):
        self.midnight = timegm(time.strptime(date, "%Y-%m-%d")) * 1000
        self.plan = plan or DAYS[date]
        self.random = random.Random(self.plan.seed)
        self.servers = {name: Server(name, self.plan.clocks[name]) for name in SERVERS}
        self.photos = {}
        self.orders = []
        self.visits = []
        self.catalog = []  # requests for other pages, only there to make the log real
        self.events = []
        self.counter = itertools.count()
        self.first_order = self.random.randrange(200_000, 900_000)
        self.next_cart = self.random.randrange(1_000_000, 5_000_000)
        self.now = 0
        self.begin()
        while self.events:
            self.now, _, action, arguments = heapq.heappop(self.events)
            action(*arguments)
        self.support()

    def later(self, delay, action, *arguments):
        heapq.heappush(self.events, (self.now + delay, next(self.counter), action, arguments))

    def between(self, low, high):
        return self.random.randrange(low, high + 1)

    def chance(self, percent):
        return self.random.randrange(10_000) < percent * 100

    def stamp(self, ms):
        whole, ms = divmod(self.midnight + ms, 1000)
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(whole)) + f",{ms:03d}"

    def begin(self):
        rush = at(self.plan.rush)
        for minute in range(24 * 60 - 20):
            rate = CARTS_PER_MINUTE[minute // 60]
            if rush <= minute * 60_000 < rush + 9 * 60_000:
                rate = 90
            rate = (rate * self.plan.traffic + self.between(0, 99)) // 100
            for _ in range(rate + self.between(-rate // 3, rate // 3)):
                self.later(minute * 60_000 + self.between(0, 59_999), self.new_customer)
        for _ in range(156):
            self.later(self.between(at("09:00"), at("18:00")), self.phone_order)
        for server in self.servers.values():
            server.last_pid = self.between(900, 4000)
            server.master = self.pid(server)
            server.idle = [self.pid(server) for _ in range(WORKERS)]
        for name, when in self.plan.restarts.items():
            self.later(at(when), self.stop, self.servers[name])
        for name, when in self.plan.opens.items():
            self.servers[name].state = "down"
            if at(when) < at("24:00"):
                self.later(at(when), self.start, self.servers[name])

    # The customers

    def new_customer(self):
        ip = f"198.{self.between(18, 19)}.{self.between(0, 255)}.{self.between(1, 254)}"
        connection = self.between(1, 1000)
        if connection <= 620:
            speed = self.between(5_000_000, 40_000_000)
        elif connection <= 930:
            speed = self.between(900_000, 5_000_000)
        elif connection <= 994:
            speed = self.between(170_000, 900_000)
        else:
            speed = self.between(50_000, 170_000)
        cart = self.new_cart(self.between(1000, 98_999), self.pick_items(), ip, speed)
        self.look_around(ip)
        self.later(self.between(0, 5000), self.press_pay, cart)

    def new_cart(self, *details):
        self.next_cart += self.between(1, 3)
        return Cart(self.next_cart, *details)

    def pick_items(self):
        items = {}
        for _ in range(self.random.choice([1, 1, 1, 2, 2, 3, 4])):
            sku = self.random.choice(PRODUCTS)
            price = self.between(6, 160) * 100 + self.random.choice([0, 50, 90, 95, 99])
            items[sku] = (sku, self.random.choice([1, 1, 1, 2, 3]), price)
        return list(items.values())

    def look_around(self, ip):
        for _ in range(self.between(1, 5)):
            end = self.now - self.between(1000, 400_000)
            path = self.random.choice(["/", "/cart", "/search?q=lamp", f"/p/{self.between(100, 180)}"])
            size, took, download = self.between(9_000, 88_000), self.between(4, 95), self.between(0, 900)
            if end > 1000:
                self.catalog.append((end, ip, path, size, took, took + download))

    def press_pay(self, cart):
        cart.visits += 1
        visit = Visit(cart, self.now)
        self.visits.append(visit)
        self.later(self.between(0, 3), self.pass_on, visit)
        if self.chance(1.6):
            self.later(self.between(150, 900), self.leave, visit, True)
        elif self.chance(17):
            self.later(self.between(2500, 11_500), self.leave, visit, False)

    def leave(self, visit, pressed_twice):
        """The customer leaves before the page starts, sometimes by pressing the button again."""
        if visit.status:
            return
        attempt = visit.attempts[-1]
        attempt.waiting = False
        attempt.took = self.now - attempt.start
        visit.status, visit.end = 499, self.now
        if pressed_twice:
            self.later(self.between(1, 15), self.press_pay, visit.cart)
        else:
            self.maybe_again(visit.cart, 45, 5000, 90_000)

    def maybe_again(self, cart, percent, soonest, latest):
        if cart.visits < 4 and self.chance(percent):
            self.later(self.between(soonest, latest), self.press_pay, cart)

    # nginx

    def pass_on(self, visit):
        """Send the visit to a server that didn't fail it, as nginx.conf says."""
        if visit.status:
            return
        if len(visit.attempts) == TRIES:
            visit.status = int(visit.attempts[-1].status)
            visit.sent = 167 if visit.status == 504 else 157
            visit.done = True
            visit.end = self.now + self.between(0, 2)
            self.maybe_again(visit.cart, 60, 4000, 45_000)
            return
        # This is how nginx itself takes turns between servers of the same weight.
        tried = [attempt.server for attempt in visit.attempts]
        others = [server for server in self.servers.values() if server not in tried]
        for server in others:
            server.weight += 1
        server = max(others, key=lambda server: server.weight)
        server.weight -= len(others)
        attempt = Attempt(visit, server, self.now)
        visit.attempts.append(attempt)
        if server.state == "down":
            attempt.connected = False
            self.fail(attempt, 502)
            return
        self.later(READ_TIMEOUT + self.between(0, 3), self.fail, attempt, 504)
        server.queue.append(attempt)
        self.take_next(server)

    def fail(self, attempt, status):
        if attempt.waiting:
            attempt.waiting = False
            attempt.status = str(status)
            attempt.took = self.now - attempt.start
            self.pass_on(attempt.visit)

    def start_page(self, attempt, status):
        """The answer of a server starts to arrive and goes to the customer right away."""
        if attempt.killed:
            return
        if not attempt.waiting:  # nginx closed this connection before
            self.free(attempt)
            return
        attempt.waiting = False
        attempt.status = str(status)
        attempt.header = self.now - attempt.start
        cart = attempt.visit.cart
        attempt.visit.status = status
        if status >= 400:
            size, download = self.between(1200, 9000), self.between(0, 1)
        else:
            # Because of the three random products, the size of a page says how many items
            # it has but not which ones. Nobody can use it to know the order.
            shown = [sku for sku, _, _ in cart.items] + self.random.sample(PRODUCTS, 3)
            size = 14_000 + sum(self.photo(sku) for sku in shown)
            size += size // 512 + self.between(0, 70)  # nginx also counts the size of each chunk
            download = size * 1000 // cart.speed
        attempt.page = (self.now, size, download)
        if status < 400 and self.chance(0.4 if download < 2000 else 5):
            breaks = self.between(download // 20, download * 4 // 5)
            self.later(breaks, self.end_page, attempt, "customer")
        else:
            self.later(download, self.end_page, attempt)

    def photo(self, sku):
        if sku not in self.photos:
            self.photos[sku] = self.between(385_000, 430_000)
        return self.photos[sku]

    def end_page(self, attempt, cut_by=None):
        """The page is whole, or the customer or the server closed the connection before."""
        visit = attempt.visit
        if visit.end or (attempt.killed and cut_by is None):
            return
        started, size, download = attempt.page
        attempt.took = self.now - attempt.start
        visit.sent = min(size * (self.now - started) // download, size * 4 // 5) if cut_by else size
        visit.done = cut_by != "customer"
        visit.whole = cut_by is None
        visit.end = self.now + (self.between(0, 90) if visit.done else 0)
        if not attempt.killed:
            self.free(attempt)
        if visit.status >= 400:
            self.maybe_again(visit.cart, 60, 5000, 120_000)
        elif cut_by:
            self.maybe_again(visit.cart, 40, 3000, 120_000)
        elif self.chance(1.4):
            same = visit.cart
            again = self.new_cart(same.customer, same.items, same.ip, same.speed)
            self.later(self.between(50_000, 540_000), self.press_pay, again)

    # The checkout servers

    def pid(self, server):
        server.last_pid += self.between(1, 9)
        return server.last_pid

    def log(self, server, pid, level, text):
        server.lines.append(f"{self.stamp(server.time(self.now))} [{pid}] {level} {text}")

    def take_next(self, server):
        while server.state == "up" and server.idle and server.queue:
            attempt = server.queue.popleft()
            attempt.pid = server.idle.pop(self.random.randrange(len(server.idle)))
            server.running.append(attempt)
            self.later(self.between(12, 90), self.look_up_cart, attempt)
            self.later(WORKER_TIMEOUT + self.between(0, 999), self.time_out, attempt)

    def free(self, attempt):
        server = attempt.server
        server.running.remove(attempt)
        if server.state == "up":
            server.idle.append(attempt.pid)
            self.take_next(server)
        else:
            self.worker_exits(server, attempt.pid)

    def how_long(self, step, attempt):
        normal = {"payment": (180, 800), "receipt": (20, 140)}[step]
        takes = self.between(*normal)
        for slow in self.plan.slow:
            here = slow.server in (None, attempt.server.name)
            if slow.step == step and here and at(slow.begin) <= self.now < at(slow.end):
                if self.chance(slow.percent):
                    takes += self.between(slow.least, slow.most)
        return takes

    def look_up_cart(self, attempt):
        cart = attempt.visit.cart
        if attempt.killed:
            return
        if len(cart.orders) > 1 and self.now - cart.orders[-1].created < 2000:
            self.later(2000, self.look_up_cart, attempt)  # payment_done says why
        elif cart.orders:
            cart.shown = self.now
            attempt.order = cart.orders[-1]
            self.write_line(attempt, self.between(1, 4), 200)
        else:
            self.later(self.how_long("payment", attempt), self.payment_done, attempt)

    def payment_done(self, attempt):
        cart = attempt.visit.cart
        if attempt.killed:
            return
        if self.now - cart.shown < 2000:
            # When a page shows an older order, no other order of the cart is saved in the
            # two seconds around it. The database has only seconds, so without this
            # nobody could tell which order was the newest one.
            self.later(2000, self.payment_done, attempt)
            return
        if self.chance(2.5):
            self.write_line(attempt, self.between(10, 40), 402)
            return
        attempt.order = self.save(cart.customer, cart.id, "web", cart.items)
        attempt.order.saved_by = attempt
        cart.orders.append(attempt.order)
        self.write_line(attempt, self.how_long("receipt", attempt), 500 if self.chance(0.5) else 201)

    def write_line(self, attempt, delay, status):
        """Two lines of one server are never closer than 60 milliseconds."""
        written = attempt.server.written
        when = self.now + delay
        while True:
            index = bisect_left(written, when - 60)
            if index == len(written) or written[index] > when + 60:
                break
            when = written[index] + 61
        insort(written, when)
        self.later(when - self.now, self.line, attempt, status)

    def line(self, attempt, status):
        if attempt.killed:
            return
        cart, order = attempt.visit.cart.id, attempt.order
        level, text = {
            200: ("INFO", f"cart={cart} was ordered before status=200"),
            201: ("INFO", f"cart={cart} order={order and order.id} status=201"),
            402: ("WARNING", f"cart={cart} payment declined status=402"),
            500: ("ERROR", f"cart={cart} order={order and order.id} receipt failed status=500"),
        }[status]
        self.log(attempt.server, attempt.pid, level, text)
        self.later(self.between(6, 14) if self.chance(8) else self.between(1, 5), self.start_page, attempt, status)

    def time_out(self, attempt):
        """gunicorn kills a worker that is busy for too long. What it saved stays saved."""
        server = attempt.server
        if attempt not in server.running or server.state != "up":
            return
        if attempt.page and self.now - attempt.page[0] > attempt.page[2] * 4 // 5:
            self.end_page(attempt)  # it makes it just in time
            return
        self.log(server, server.master, "CRITICAL", f"WORKER TIMEOUT (pid:{attempt.pid})")
        self.log(server, attempt.pid, "ERROR", "Error handling request")
        attempt.killed = True
        self.later(self.between(110, 190), self.connection_closes, attempt)

    def connection_closes(self, attempt):
        server = attempt.server
        server.running.remove(attempt)
        self.worker_exits(server, attempt.pid)
        if attempt.page:
            self.end_page(attempt, "server")
        else:
            self.fail(attempt, 502)
        self.later(self.between(20, 60), self.new_worker, server, server.master)

    def new_worker(self, server, master):
        if server.state == "up" and server.master == master:
            pid = self.pid(server)
            self.log(server, pid, "INFO", f"Booting worker with pid: {pid}")
            server.idle.append(pid)
            self.take_next(server)

    def stop(self, server):
        """The workers finish what they are doing, but nobody takes what is in the queue."""
        self.log(server, server.master, "INFO", "Handling signal: term")
        server.state = "stopping"
        idle, server.idle = server.idle, []
        for pid in idle:
            self.worker_exits(server, pid)
        if not server.running:
            self.later(100, self.master_exits, server)

    def worker_exits(self, server, pid):
        self.log(server, pid, "INFO", f"Worker exiting (pid: {pid})")
        if server.state == "stopping" and not server.running and not server.idle:
            self.later(self.between(30, 190), self.master_exits, server)

    def master_exits(self, server):
        if server.state != "stopping":
            return
        self.log(server, server.master, "INFO", "Shutting down: Master")
        server.state = "down"
        waiting = list(server.queue)
        server.queue.clear()
        for attempt in waiting:
            self.fail(attempt, 502)
        self.later(self.between(2500, 6500), self.start, server)

    def start(self, server):
        server.master = self.pid(server)
        server.state, server.idle = "up", []
        for text in (
            "Starting gunicorn 27.0.1",
            f"Listening at: http://0.0.0.0:8000 ({server.master})",
            "Using worker: sync",
        ):
            self.log(server, server.master, "INFO", text)
        for _ in range(WORKERS):
            self.new_worker(server, server.master)

    # The orders

    def save(self, customer, cart, channel, items):
        order = Order(self.first_order + len(self.orders), customer, cart, channel, items, self.now)
        self.orders.append(order)
        return order

    def phone_order(self):
        self.save(self.between(1000, 98_999), None, "phone", self.pick_items())

    def support(self):
        """Support cancelled some orders already, before anybody asked for the list."""
        ghosts = {order.id for order in self.ghosts()}
        for order in self.orders:
            if self.chance(8 if order.id in ghosts else 0.5):
                order.status = "cancelled"

    def seen(self):
        """The orders whose confirmation page was sent whole."""
        return {
            visit.attempts[-1].order.id
            for visit in self.visits
            if visit.status in (200, 201) and visit.whole
        }

    def ghosts(self):
        """The right answer."""
        seen = self.seen()
        return [
            order for order in self.orders
            if order.channel == "web" and order.status == "paid" and order.id not in seen
        ]

    def why(self, order):
        """Why nobody saw an order, for the messages of the tests."""
        attempt = order.saved_by
        if attempt.killed and not attempt.page:
            return "the worker was killed before it wrote a line"
        if attempt.status in ("502", "504"):
            return "nginx had already given up on the server"
        if attempt.status == "-":
            return "the customer had already left"
        if attempt.status == "500":
            return "the customer got an error page"
        if attempt.killed:
            return "the server cut the page"
        return "the connection of the customer broke"

    # The files

    def nginx_lines(self):
        lines = []
        for visit in self.visits:
            attempts = visit.attempts
            lines.append((visit.end, (
                f'{visit.cart.ip} {seconds(self.midnight + visit.end)} "POST /checkout HTTP/1.1" '
                f'{visit.status} {visit.sent} rt={seconds(visit.end - visit.start)} '
                f'done={"OK" if visit.done else ""} '
                f'up="{", ".join(SERVERS[a.server.name] for a in attempts)}" '
                f'ust="{", ".join(a.status for a in attempts)}" '
                f'uct="{", ".join("0.000" if a.connected else "-" for a in attempts)}" '
                f'uht="{", ".join(seconds(a.header) for a in attempts)}" '
                f'urt="{", ".join(seconds(a.took) for a in attempts)}"'
            )))
        for number, (end, ip, path, size, took, total) in enumerate(self.catalog):
            lines.append((end, (
                f'{ip} {seconds(self.midnight + end)} "GET {path} HTTP/1.1" 200 {size} '
                f'rt={seconds(total)} done=OK up="{CATALOG[number % 2]}" ust="200" '
                f'uct="0.000" uht="{seconds(took)}" urt="{seconds(took)}"'
            )))
        return [line for _, line in sorted(lines, key=lambda line: line[0])]

    def write(self, folder):
        folder.mkdir(parents=True)
        (folder / "access.log").write_text("\n".join(self.nginx_lines()) + "\n")
        for server in self.servers.values():
            (folder / f"{server.name}.log").write_text("".join(line + "\n" for line in server.lines))
        with sqlite3.connect(folder / "shop.db") as database:
            database.executescript("""
                CREATE TABLE orders (
                    id INTEGER PRIMARY KEY,
                    customer_id INTEGER NOT NULL,
                    cart_id INTEGER,
                    channel TEXT NOT NULL,
                    total_cents INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE order_items (
                    order_id INTEGER NOT NULL REFERENCES orders (id),
                    sku TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    price_cents INTEGER NOT NULL
                );
            """)
            for order in self.orders:
                total = sum(quantity * price for _, quantity, price in order.items)
                database.execute(
                    "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (order.id, order.customer, order.cart, order.channel, total, order.status,
                     self.stamp(order.created)[:19]),
                )
                database.executemany(
                    "INSERT INTO order_items VALUES (?, ?, ?, ?)",
                    [(order.id, *item) for item in order.items],
                )
        database.close()


if __name__ == "__main__":
    for name in sys.argv[2:] or DAYS:
        Day(name).write(Path(sys.argv[1]) / name)
