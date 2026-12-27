"""Visual checks of the phone pages (D-072): the real Grafana 13.3.1 with invented data in a real browser.

    pip install -r visual/requirements.txt && playwright install chromium
    python -X utf8 -B visual/check.py [--out DIR]

Needs Linux with Docker; CI runs it on every push (.github/workflows/tests.yml, job visual) and keeps the
screenshots. Never run it against the PC's Grafana: it starts its own, on the same port 8890, from a copy of this
folder. Each phone page is opened at two phone sizes and must have:
- no panel with an error or without data, no page or table wider than the screen, no cut panel title;
- its first panel near the top: the links take at most two lines;
- readable text by axe-core (WCAG AA contrast) in the panels.
On the PC size «Сейчас» keeps its links in one strip (D-063). The screenshots are to look at, not compared.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data  # noqa: E402
from boards.nav import LINKS, PHONE_TABS  # noqa: E402

DOWNLOAD = json.loads((ROOT / "DOWNLOAD.json").read_text(encoding="utf-8"))
IMAGE = ("grafana/grafana:" + DOWNLOAD["grafana"]["version"]
         + "@sha256:0615ec4fbd4072004b7d86b46ded63013a74b7d6eb1119273dd89e8fa25c13cf")
URL = "http://127.0.0.1:8890"
CONTAINER = "grafana-visual-check"
PHONES = ((360, 800), (412, 915))
PC = (1536, 830)
FIRST_PANEL_Y = 120  # px: «Период» and the links in two lines above it

# What the browser measures. Grafana draws a table in its own scrolling box, so a table can be cut while the page
# is not; a title is cut by an ellipsis.
MEASURE = """() => {
  const panels = [...document.querySelectorAll('section[data-testid^="data-testid Panel header"]')];
  const title = p => p.dataset.testid.replace('data-testid Panel header ', '');
  const wide = e => e.scrollWidth > e.clientWidth + 1;
  return {
    titles: panels.map(title),
    firstY: Math.min(...panels.map(p => p.getBoundingClientRect().top)),
    pageWidth: document.documentElement.scrollWidth,
    errors: panels.filter(p => p.querySelector('[data-testid*="Panel status error"]')).map(title),
    empty: panels.filter(p => /No data|Нет данных|нет данных за|Field not found/.test(p.innerText)).map(title),
    cutTitles: panels.filter(p => [...p.querySelectorAll('h2')].some(wide)).map(title),
    wideTables: panels.filter(p => [...p.querySelectorAll('[role="grid"]')].some(wide)).map(title),
    cutCells: panels.filter(p => [...p.querySelectorAll('[role="gridcell"], [role="columnheader"]')].some(c => {
      if (!c.innerText.trim()) return false;
      const text = document.createRange();
      text.selectNodeContents(c);
      const inner = text.getBoundingClientRect(), box = c.getBoundingClientRect();
      return inner.right > box.right + 1 || inner.top < box.top || inner.bottom > box.bottom || wide(c)
        || [...c.querySelectorAll('*')].some(wide);
    })).map(title),
    grids: panels.filter(p => p.querySelector('[role="grid"]')).length,
  };
}"""
LINK_LINES = """titles => new Set([...document.querySelectorAll('a')]
  .filter(a => titles.includes(a.innerText.trim())).map(a => Math.round(a.getBoundingClientRect().top))).size"""


def plugin(folder):
    """The SQLite source of DOWNLOAD.json, the archive the PC runs, checked by its SHA-256."""
    record = DOWNLOAD["sqlite_plugin"]
    with urllib.request.urlopen(record["url"], timeout=120) as response:
        archive = response.read()
    if hashlib.sha256(archive).hexdigest() != record["sha256"]:
        raise SystemExit("sqlite plugin: SHA-256 differs from DOWNLOAD.json")
    (folder / "plugin.zip").write_bytes(archive)
    with zipfile.ZipFile(folder / "plugin.zip") as z:
        z.extractall(folder / "plugins")
    for binary in (folder / "plugins").rglob("gpx_*"):
        binary.chmod(0o755)


def site(folder):
    """A copy of the pages and sources whose databases are the invented ones."""
    shutil.copytree(ROOT / "dashboards", folder / "site/dashboards")
    for part in ("dashboards", "datasources"):
        shutil.copytree(ROOT / "provisioning" / part, folder / "site/provisioning" / part)
    shutil.copy(ROOT / "grafana.ini", folder / "site")
    sources = folder / "site/provisioning/datasources/sqlite.yaml"
    lines = sources.read_text(encoding="utf-8").splitlines()
    lines = [f"      path: /db/{line.rsplit('/', 1)[1]}" if line.startswith("      path: ") else line for line in lines]
    sources.write_text("\n".join(lines), encoding="utf-8")
    (folder / "db").mkdir()
    data.databases(folder / "db")


def start(folder):
    subprocess.run(["docker", "run", "--detach", "--rm", "--name", CONTAINER, "--network", "host",
                    "--volume", f"{folder}/site:/site:ro", "--volume", f"{folder}/plugins:/plugins:ro",
                    "--volume", f"{folder}/db:/db", "--workdir", "/site", "--entrypoint", "grafana", IMAGE,
                    "server", "--homepath", "/usr/share/grafana", "--config", "/site/grafana.ini",
                    "cfg:paths.data=/tmp/data", "cfg:paths.logs=/tmp/logs", "cfg:paths.plugins=/plugins",
                    "cfg:paths.provisioning=/site/provisioning"], check=True, stdout=subprocess.DEVNULL)
    for _ in range(90):
        try:
            with urllib.request.urlopen(f"{URL}/api/dashboards/uid/m-now", timeout=2):
                return
        except OSError:
            time.sleep(1)
    raise SystemExit("Grafana did not start")


def check_phone(browser, uid, size, out):
    """The problems of one page on one phone, as texts. The window is as tall as the page: Grafana draws only the
    panels in view."""
    from axe_playwright_python.sync_playwright import Axe
    board = json.loads((ROOT / f"dashboards/{uid}.json").read_text(encoding="utf-8"))
    height = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in board["panels"]) * 38 + 200
    context = browser.new_context(viewport={"width": size[0], "height": height}, device_scale_factor=2, is_mobile=True,
                                  has_touch=True, locale="ru-RU", timezone_id="Europe/Kyiv")
    page = context.new_page()
    page.goto(f"{URL}/d/{uid}?kiosk")
    expected = [p["title"] for p in board["panels"]]
    # Until every panel is there and none waits for its first answer; a page that never settles is measured as is.
    seen = {}
    for _ in range(40):
        page.wait_for_timeout(500)
        seen = page.evaluate(MEASURE)
        if sorted(seen["titles"]) == sorted(expected) and not seen["empty"]:
            break
    page.wait_for_timeout(1000)
    seen = page.evaluate(MEASURE)
    page.screenshot(path=out / f"{uid}-{size[0]}.png")
    found = []
    if sorted(seen["titles"]) != sorted(expected):
        found.append(f"panels {seen['titles']} instead of {expected}")
    if seen["pageWidth"] > size[0]:
        found.append(f"the page is {seen['pageWidth']} px wide")
    if seen["firstY"] is None or seen["firstY"] > FIRST_PANEL_Y:
        found.append(f"the first panel starts at {seen['firstY']} px")
    tables = sum(p["type"] == "table" for p in board["panels"])
    if seen["grids"] != tables:
        found.append(f"{seen['grids']} tables found for {tables} on the page: the check no longer sees them")
    found += [f"{what}: {', '.join(seen[key])}" for key, what in (
        ("errors", "panels with an error"), ("empty", "panels without data"), ("cutTitles", "cut titles"),
        ("cutCells", "tables with cut text"),
        ("wideTables", "tables wider than the screen")) if seen[key]]
    axe = Axe().run(page, context="section", options={"runOnly": ["color-contrast"]})
    for violation in axe.response["violations"]:
        found += [f"contrast: {node['target'][0]} {node['any'][0]['message']}" for node in violation["nodes"]]
    context.close()
    return found


def check_pc(browser, out):
    """The strip of links of the PC pages stays one line with the link to the phone pages in it."""
    context = browser.new_context(viewport={"width": PC[0], "height": PC[1]}, locale="ru-RU")
    page = context.new_page()
    found = []
    for uid in ("now", "collector-upwork"):
        page.goto(f"{URL}/d/{uid}?kiosk")
        page.get_by_text("Телефон", exact=True).wait_for()
        page.wait_for_timeout(1500)
        page.screenshot(path=out / f"{uid}-{PC[0]}.png")
        lines = page.evaluate(LINK_LINES, [link["title"] for link in LINKS])
        if lines != 1:
            found.append(f"{uid}: the links take {lines} lines at {PC[0]} px")
    context.close()
    return found


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("visual-out"))
    out = parser.parse_args(argv).out
    out.mkdir(parents=True, exist_ok=True)
    from playwright.sync_api import sync_playwright
    problems = {}
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        plugin(folder)
        site(folder)
        subprocess.run(["chmod", "-R", "a+rwX", name], check=True)  # the container has a user of its own
        servers = data.servers()
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            start(folder)
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=os.environ.get("VISUAL_CHROMIUM"))
                for tab in PHONE_TABS:
                    for size in PHONES:
                        problems[f"{tab.uid} {size[0]}×{size[1]}"] = check_phone(browser, tab.uid, size, out)
                problems[f"ПК {PC[0]}×{PC[1]}"] = check_pc(browser, out)
                browser.close()
        finally:
            subprocess.run(["docker", "stop", "--time", "2", CONTAINER], stdout=subprocess.DEVNULL)
            for server in servers:
                server.shutdown()
    for where, found in problems.items():
        print(("ERR " if found else "ok  ") + where)
        for text in found:
            print(f"    {text}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{where}: {text}")
    return 1 if any(problems.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
