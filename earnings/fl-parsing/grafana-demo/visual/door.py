"""The public pages as a guest gets them (D-074): nginx of stack/compose.yaml in front of the Grafana of check.py.

The config is the one the PC runs, only its two neighbours are this machine: Grafana, and instead of Alloy a
listener that keeps the lines of the visit log.

    python -X utf8 -B visual/door.py http://127.0.0.1:8891     # the running proxy of the PC, or its address outside

asks a running proxy for what a guest must not get and looks through what they do get; it starts nothing."""

import contextlib
import json
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import publish  # noqa: E402
from boards.public import PAGES  # noqa: E402

COMPOSE = ROOT.parents[2] / "stack/compose.yaml"
CONTAINER = "door-visual-check"
URL = "http://127.0.0.1:8080"
GUEST = "203.0.113.7"  # an address for documentation, RFC 5737
TOKEN = PAGES[0].token
# What a guest must not get. The first ones answer on the Grafana behind.
REFUSED = [("GET", path) for path in (
    "/api/health", "/api/search", "/api/frontend/settings", "/bootdata", "/d/now", "/d/visits", "/explore", "/login",
    "/metrics", "/api/dashboards/uid/visits", "/api/datasources/proxy/uid/loki/loki/api/v1/labels", "/wp-login.php",
    f"/public-dashboards/{9:032x}", f"/api/public/dashboards/{9:032x}",
    f"/public-dashboards/{TOKEN}/../../d/now", "/public/build/..%2f..%2fapi/health", "//api/health")] + [
    ("POST", "/api/ds/query"), ("POST", "/login"), ("POST", f"/public-dashboards/{TOKEN}"),
    ("GET", f"/api/public/dashboards/{TOKEN}/panels/2/query")]
# Of the machine behind: no address, no folder.
PRIVATE = re.compile(r"127\.0\.0\.1|localhost|host\.docker|[A-Z]:[/\\]|\.data/|/home/|10\.\d+\.\d+\.\d+|192\.168\.")


def compose():
    out = subprocess.run(["docker", "compose", "-f", str(COMPOSE), "config", "--format", "json"], check=True,
                         capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(out)


@contextlib.contextmanager
def door():
    """The proxy, as long as the block runs; the pages are published first. Gives the socket of the visit log."""
    publish.publish(publish.Grafana("http://127.0.0.1:8890", "visual-check"))
    config = compose()
    log = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    log.bind(("127.0.0.1", 1514))
    log.settimeout(5)
    with log, tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "nginx.conf"
        path.write_text(config["configs"]["door"]["content"].replace("$$", "$"), encoding="utf-8")
        path.chmod(0o644)
        Path(folder).chmod(0o755)
        subprocess.run(["docker", "run", "--detach", "--rm", "--name", CONTAINER, "--network", "host",
                        "--add-host", "alloy:127.0.0.1", "--add-host", "host.docker.internal:127.0.0.1",
                        "--volume", f"{path}:/etc/nginx/nginx.conf:ro", config["services"]["door"]["image"]],
                       check=True, stdout=subprocess.DEVNULL)
        try:
            for _ in range(30):
                with contextlib.suppress(OSError):
                    if ask("GET", "/robots.txt")[0] == 200:
                        break
                time.sleep(0.5)
            yield log
        finally:
            subprocess.run(["docker", "stop", "--time", "2", CONTAINER], stdout=subprocess.DEVNULL)


def ask(method, path, url=URL):
    request = urllib.request.Request(url + path, b"{}" if method == "POST" else None, method=method,
                                     headers={"X-Forwarded-For": GUEST, "User-Agent": "visual-check"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, ""


def visits(log):
    """The lines of the log that have come by now."""
    out = []
    with contextlib.suppress(TimeoutError):
        while True:
            line = log.recv(8192).decode("utf-8")
            out.append(json.loads(line[line.index("{"):]))
            log.settimeout(0.5)
    log.settimeout(5)
    return out


def refusals(url=URL):
    return [f"{method} {path} answers {status}" for method, path in REFUSED
            if (status := ask(method, path, url)[0]) not in (400, 403, 404)]


def leaks(url=URL):
    """What the pages give away besides what they show, and what does not answer."""
    found = []
    for page in PAGES:
        texts = {"the page": ask("GET", page.path, url)[1]}
        status, text = ask("GET", f"/api/public/dashboards/{page.token}", url)
        texts["the dashboard"] = text
        panels = [p for p in json.loads(text)["dashboard"]["panels"] if p["type"] != "text"]
        for p in panels:
            status, text = ask("POST", f"/api/public/dashboards/{page.token}/panels/{p['id']}/query", url)
            texts[f"«{p['title']}»"] = text
            if status != 200:
                found.append(f"{page.path}: «{p['title']}» answers {status}")
        for name, text in texts.items():
            if hit := PRIVATE.search(text):
                found.append(f"{page.path}: {name} gives away {text[max(0, hit.start() - 40):hit.end() + 40]!r}")
            if name.startswith("«") and (hit := re.search(r'"(seller|employer|freelancer|login|country)\w*"', text)):
                found.append(f"{page.path}: {name} has the column {hit.group()}")
    return found


def problems(log):
    """What a guest gets that they must not, and what the log of visits misses."""
    found = refusals()
    visits(log)
    found += leaks()
    seen = [(v["ip"], v["page"], v["status"], v["agent"]) for v in visits(log)]
    wanted = [(GUEST, page.title, 200, "visual-check") for page in PAGES]
    if seen != wanted:
        found.append(f"the log of visits has {seen}")
    ask("GET", "/wp-login.php")
    if [(v["ip"], v["page"], v["path"], v["status"]) for v in visits(log)] != [(GUEST, "", "/wp-login.php", 404)]:
        found.append("a refusal is not in the log of visits")
    return found


if __name__ == "__main__":
    address = sys.argv[1].rstrip("/")
    wrong = refusals(address) + leaks(address)
    print("\n".join(wrong) or f"ok: {len(REFUSED)} refusals, {len(PAGES)} pages")
    raise SystemExit(bool(wrong))
