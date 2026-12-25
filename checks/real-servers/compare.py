"""What do real nginx and gunicorn write when a checkout goes wrong?

The simulated days of ghost-orders write their logs by themselves. This runs the
nginx.conf, the gunicorn.conf.py and the server.py of the task for real, with shorter
waits, and checks that nginx writes the same kind of line in every case.

It needs the small network buffers of the shop, see checks.yml. With the usual ones Linux
takes a whole page at once, so a slow customer doesn't keep a worker busy.
"""

import re
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

SERVERS = {"app1": "127.0.0.11", "app2": "127.0.0.12", "app3": "127.0.0.13"}
NGINX_LOG = Path("/var/log/nginx/access.log")
LOGS = [NGINX_LOG, *(Path(f"/tmp/{name}.log") for name in SERVERS)]
FAST, SLOW = "0.05", "0.6"  # nginx waits for 0.3 seconds, and gunicorn for 1 or 2
different = []


def prepare():
    config = Path("/lab/nginx.conf").read_text()
    config = config.replace("worker_processes auto;", "worker_processes 1;")
    config = config.replace("listen 443 ssl;", "listen 80;")
    config = config.replace("proxy_read_timeout 6s;", "proxy_read_timeout 300ms;")
    config = re.sub(r"\n\s*ssl_certificate.*", "", config)
    config = re.sub(r"10\.0\.4\.1(\d)", r"127.0.0.1\1", config)
    Path("/etc/nginx/nginx.conf").write_text(config)

    settings = Path("gunicorn.conf.py").read_text()
    for name in SERVERS:
        Path(f"/tmp/{name}.conf.py").write_text(settings.replace("/var/log/checkout.log", f"/tmp/{name}.log"))

    with sqlite3.connect("/tmp/shop.db") as database:
        database.executescript("""
            CREATE TABLE carts (id INTEGER PRIMARY KEY, payments TEXT, items INTEGER, tries INTEGER);
            CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id, cart_id, channel, total_cents, status);
            CREATE TABLE order_items (order_id, sku, quantity, price_cents);
            CREATE TABLE products (sku);
            INSERT INTO products VALUES ('LAMP-1'), ('RUG-2'), ('SOFA-3'), ('DESK-4');
        """)


def start(name):
    return subprocess.Popen([
        "gunicorn", "server:app", "--config", f"/tmp/{name}.conf.py",
        "--bind", f"{SERVERS[name]}:8000", "--workers", "1", "--timeout", "1",
    ], stderr=subprocess.DEVNULL)


def customer(cart, payments=FAST, items=1, leave_after=None, speed=None, break_after=None):
    with sqlite3.connect("/tmp/shop.db", timeout=5) as database:
        database.execute("INSERT OR IGNORE INTO carts VALUES (?, ?, ?, 0)", (cart, payments, items))
    connection = socket.create_connection(("127.0.0.1", 80))
    connection.sendall(
        "POST /checkout HTTP/1.1\r\nHost: shop.example.com\r\nConnection: close\r\n"
        f"Cookie: cart={cart}\r\nContent-Length: 0\r\n\r\n".encode()
    )
    started = time.time()
    if leave_after:
        time.sleep(leave_after)
        connection.close()
        return
    while piece := connection.recv(16_384):
        if speed:
            time.sleep(len(piece) / speed)
        if break_after and time.time() - started > break_after:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            break
    connection.close()


def read(path):
    return path.read_text().splitlines() if path.exists() else []


def case(title, expected, cart, wait=0.4, during=None, **options):
    """Send one checkout and show what everybody wrote. nginx has to write what we expect."""
    before = {path: len(read(path)) for path in LOGS}
    if during:
        during()
    customer(cart, **options)
    time.sleep(wait)
    print(f"\n{title}")
    for path, seen in before.items():
        for line in read(path)[seen:]:
            print(f"  {path.stem:6}", line)
    if not any(re.search(expected, line) for line in read(NGINX_LOG)[before[NGINX_LOG]:]):
        print("  THIS IS NOT WHAT THE SIMULATION WRITES")
        different.append(title)


def main():
    if int(Path("/proc/sys/net/ipv4/tcp_rmem").read_text().split()[2]) > 65_536:
        sys.exit("start this with the network buffers that are in checks.yml")
    prepare()
    running = {name: start(name) for name in SERVERS}
    subprocess.run(["nginx"], check=True)
    time.sleep(1.5)

    case("a normal checkout", r'" 201 \d+ rt=\S+ done=OK .*ust="201"', 1)
    case("the customer presses the button again", r'" 200 \d+ rt=\S+ done=OK .*ust="200"', 1)
    case("the first server is slow, so nginx asks the next one",
         r'" 201 \d+ rt=\S+ done=OK .*ust="504, 201" .*uht="-, 0', 2, payments=f"{SLOW},{FAST}")
    case("two slow servers", r'" 504 167 rt=\S+ done=OK .*ust="504, 504"', 3, payments=SLOW, wait=0.6)
    case("the customer leaves while waiting",
         r'" 499 0 rt=\S+ done= .*ust="-" .*uht="-"', 4, payments=SLOW, leave_after=0.1, wait=0.8)
    case("a slow customer, so the response time has the download in it",
         r'" 201 \d+ rt=\S+ done=OK .*uht="0\.[0-2]\d+" urt="(0\.[5-9]|[1-9])', 5, speed=2_500_000)
    case("the connection of the customer breaks",
         r'" 201 \d+ rt=\S+ done= .*ust="201"', 6, speed=2_000_000, break_after=0.4)
    case("the worker is killed while it sends 2.4 MB, and nginx still says OK",
         r'" 201 (1\d{6}|\d{3,6}) rt=\S+ done=OK .*ust="201"', 7, items=3, speed=500_000, wait=1.5)

    def keep_everybody_busy():
        for cart in (8, 9, 10):
            threading.Thread(target=customer, args=(cart, "0.7")).start()
        time.sleep(0.05)

    case("cart 11 waits behind busy workers, which still take it after nginx gave up",
         r'ust="504, 504"', 11, during=keep_everybody_busy, wait=1.5)

    running["app1"].terminate()
    running["app1"].wait()

    def two_more():  # one of three checkouts goes to app1 first
        customer(12)
        customer(13)

    case("app1 is down", r'ust="502, 201" uct="-, 0', 14, during=two_more, wait=0.2)

    subprocess.run(["nginx", "-s", "stop"], stderr=subprocess.DEVNULL)
    for server in running.values():
        server.terminate()
    sys.exit(f"{len(different)} cases are different" if different else 0)


main()
