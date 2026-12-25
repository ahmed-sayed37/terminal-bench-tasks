"""Try the reference solution on many random days, with random trouble and random clocks.

    python checks/random_days.py 100

If it's exact on all of them, the files of a day are really enough to know the answer.
This needs only Python.
"""

import random
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TASK = Path(__file__).resolve().parent.parent / "tasks" / "ghost-orders"
SOLUTION = TASK / "solution" / "find_ghosts.py"
sys.dont_write_bytecode = True
sys.path.insert(0, str(TASK / "environment"))

from shop_day import SERVERS, Day, Plan, Slow, at, clock, set_every_half_hour, set_right, slowed_down

DATE = "2026-11-27"
MINUTE = 60_000


def time_of_day(ms):
    return f"{ms // 3_600_000:02}:{ms // MINUTE % 60:02}:{ms // 1000 % 60:02}"


def random_plan(seed):
    choose = random.Random(seed)
    rush = choose.choice(["11:00", "13:00", "18:00", "20:00"])

    def busy():
        """A moment in the rush, or any other moment of the day."""
        in_rush = at(rush) + choose.randrange(10 * MINUTE)
        return choose.choice([in_rush, choose.randrange(at("09:00"), at("21:30"))])

    slow, restarts = [], {}
    for _ in range(choose.randrange(1, 4)):
        begin = busy()
        end = begin + choose.randrange(4, 20) * MINUTE
        server = choose.choice([None, *SERVERS])
        percent = choose.randrange(20, 45) if server is None else choose.randrange(35, 70)
        step = choose.choice(["payment", "payment", "receipt"])
        slow.append(Slow(
            step, server, time_of_day(begin), time_of_day(end),
            percent, choose.randrange(1500, 3500), choose.randrange(7000, 14_000),
        ))
        if server and choose.random() < 0.5:
            restarts[server] = time_of_day(end)

    def random_clock():
        error = choose.choice([-1, 1]) * choose.randrange(300, 240_000)
        fast = choose.randrange(-60, 61)
        kind = choose.choice(["right", "wrong", "zone", "jump", "two jumps", "slowly", "every half hour"])
        if kind == "right":
            return clock()
        if kind == "wrong":
            return clock(error, fast)
        if kind == "zone":
            return clock(choose.choice([-2, -1, 1, 2, 3]) * 60 * MINUTE + error // 100, fast)
        if kind == "jump":
            return set_right(error, time_of_day(busy()), fast)
        if kind == "every half hour":
            return set_every_half_hour(fast * 10)
        if kind == "slowly":
            return slowed_down(choose.choice([-1, 1]) * choose.randrange(25_000, 150_000), time_of_day(busy()))
        first, second = sorted([busy(), busy()])
        second = max(second, first + 10 * MINUTE)
        return [(0, error, 0), (first, -error // 2, fast), (second, 2, 0)]

    clocks = {name: random_clock() for name in SERVERS}
    opens = {choose.choice(list(SERVERS)): choose.choice(["12:00", "24:00"])} if choose.random() < 0.2 else {}
    for name in opens:
        restarts.pop(name, None)
    traffic = choose.choice([5, 15, 40, 70, 100, 130])
    return Plan(seed, slow, clocks, restarts, opens, rush, traffic)


def check(seed):
    day = Day(DATE, random_plan(seed))
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder) / DATE
        day.write(folder)
        run = subprocess.run([sys.executable, SOLUTION, folder], capture_output=True, text=True)
    expected = {order.id for order in day.ghosts()}
    return seed, run.returncode == 0 and {int(order) for order in run.stdout.split()} == expected


def main():
    seeds = range(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
    with ProcessPoolExecutor() as pool:
        wrong = [seed for seed, right in pool.map(check, seeds) if not right]
    print(f"{len(seeds) - len(wrong)} of {len(seeds)} random days are right")
    if wrong:
        sys.exit(f"wrong seeds: {wrong}")


if __name__ == "__main__":
    main()
