"""Give the reference solution, no script at all and eleven wrong scripts to the real tests.

    python checks/run_checks.py

It needs only Docker. The network of the tests is turned off here, because they don't need it.
"""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASK = ROOT / "tasks" / "ghost-orders"
sys.dont_write_bytecode = True
sys.path[:0] = [str(TASK / "solution"), str(ROOT / "checks")]

from wrong_answers import WRONG_ANSWERS

WRAPPER = """import runpy, sys
sys.argv = ["wrong_answers.py", "{name}", sys.argv[1]]
runpy.run_path("/checks/wrong_answers.py", run_name="__main__")
"""


def docker(*arguments, check=True):
    run = subprocess.run(["docker", *map(str, arguments)], capture_output=True, text=True)
    if check and run.returncode:
        raise RuntimeError(f"docker {arguments[0]} failed: {run.stderr.strip()}")
    return run.stdout.strip()


def same_files():
    """The tests have their own copy of some files, because Docker can't see the other folder."""
    pairs = [("shop_day.py", "shop_day.py"), ("nginx.conf", "app/nginx.conf")]
    pairs += [(f"checkout/{name}", f"app/checkout/{name}") for name in ("server.py", "gunicorn.conf.py")]
    for mine, copy in pairs:
        if (TASK / "environment" / mine).read_bytes() != (TASK / "tests" / copy).read_bytes():
            sys.exit(f"{mine} is not the same in environment and tests")


def reference(folder):
    """Run solve.sh in the container of the task, and take out the script that it writes."""
    container = docker("create", "ghost-orders", "bash", "/solution/solve.sh")
    try:
        docker("cp", TASK / "solution", f"{container}:/solution")
        docker("start", "--attach", container)
        docker("cp", f"{container}:/app/find_ghosts.py", folder / "find_ghosts.py")
    finally:
        docker("rm", "--force", container)


def run(name):
    """What the tests say about one script: the days that are right, and the reward."""
    container = docker("create", "--network", "none", "ghost-orders-tests", "bash", "/tests/test.sh")
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        try:
            if name == "reference solution":
                reference(folder)
            elif name != "no script":
                (folder / "find_ghosts.py").write_text(WRAPPER.format(name=name))
                docker("cp", ROOT / "checks", f"{container}:/checks")
                docker("cp", TASK / "solution", f"{container}:/solution")
            if (folder / "find_ghosts.py").exists():
                (folder / "find_ghosts.py").chmod(0o644)
                docker("cp", folder / "find_ghosts.py", f"{container}:/app/find_ghosts.py")
            docker("start", "--attach", container)
            docker("cp", f"{container}:/logs/verifier/ctrf.json", folder)
            docker("cp", f"{container}:/logs/verifier/reward.txt", folder)
        finally:
            docker("rm", "--force", container)
        tests = json.loads((folder / "ctrf.json").read_text())["results"]["tests"]
        right = sum(test["status"] == "passed" for test in tests)
        return name, right, len(tests), int((folder / "reward.txt").read_text())


def main():
    same_files()
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(
            lambda image: docker("build", "--quiet", "--tag", *image),
            [("ghost-orders", TASK / "environment"), ("ghost-orders-tests", TASK / "tests")],
        ))
    names = ["reference solution", "no script", *(answer.__name__ for answer in WRONG_ANSWERS)]
    as_expected = True
    print(f"{'script':28}{'right days':>12}{'reward':>8}", flush=True)
    with ThreadPoolExecutor(4) as pool:
        for name, right, days, reward in pool.map(run, names):
            print(f"{name:28}{f'{right} of {days}':>12}{reward:8}", flush=True)
            as_expected &= reward == (name == "reference solution")
    sys.exit(0 if as_expected else "a reward is not what it should be")


if __name__ == "__main__":
    main()
