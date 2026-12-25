"""Run /app/find_ghosts.py on every day and compare its list with what really happened.

The expected lists don't come from the reference solution. The simulation in shop_day.py
knows which confirmation pages were sent whole. The agent has the first day only.
"""

import os
import signal
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from shop_day import DAYS, Day

SCRIPT = Path("/app/find_ghosts.py")
NOBODY = ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups", "--no-new-privs"]


def run(folder):
    """Run the script as a user that can't read the tests, and stop everything it started."""
    with tempfile.TemporaryFile("w+") as output, tempfile.TemporaryFile("w+") as errors:
        process = subprocess.Popen(
            [*NOBODY, "python3", SCRIPT, folder],
            stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
            cwd="/tmp", env={"PATH": os.environ["PATH"]}, start_new_session=True,
        )
        try:
            code = process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            pytest.fail("the script needs more than a minute")
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        output.seek(0)
        errors.seek(0)
        assert code == 0, f"the script failed: {errors.read()[-500:]}"
        return output.read().split("\n")


@pytest.mark.parametrize("date", DAYS)
def test_day(date):
    assert SCRIPT.is_file(), f"{SCRIPT} doesn't exist"
    lines = [line.strip() for line in run(Path("/app/days") / date) if line.strip()]
    strange = [line for line in lines if not line.isdecimal()]
    assert not strange, f"these lines are not order numbers: {strange[:3]}"
    assert len(lines) == len(set(lines)), "some orders are printed more than once"

    day = Day(date)
    expected = {order.id: day.why(order) for order in day.ghosts()}
    printed = {int(line) for line in lines}
    missing = Counter(why for order, why in expected.items() if order not in printed)
    extra = printed - set(expected)
    assert not missing and not extra, (
        f"{missing.total()} of {len(expected)} orders are missing {dict(missing)}"
        f" and {len(extra)} are extra, for example {sorted(extra)[:3]}"
    )
