"""Visual checks of the pages (D-072, D-073, D-074): the real Grafana 13.3.1 with invented data in a real browser.

    pip install -r visual/requirements.txt && playwright install chromium
    python -X utf8 -B visual/check.py [--out DIR] [--pages now,m-now] [--before origin/main]

Needs Linux with Docker; CI runs it on every push (.github/workflows/tests.yml, job visual) and keeps the
screenshots. Never run it against the PC's Grafana: it starts its own, on the same port 8890. Every page is opened
at two phone sizes (the pages of PHONE_TABS) or three PC sizes, with its collapsed rows open, and must have:
- no panel with an error or without data, no page wider than the screen, no cut panel title;
- no table that hides columns behind its edge and no cut text, but for the columns of CUT_OK on the PC pages;
- no texts over each other; readable text by axe-core (WCAG AA contrast) in the panels;
- on a phone the first panel near the top, on the PC the links in one strip from 1536 px (D-063).
The pages for the internet (public-*) are opened through the proxy the PC runs, at the phone and the PC sizes, and
the proxy is asked for what a guest must not get (visual/door.py).

--before REF also takes the pages that differ from REF as they were there and joins the pictures: before on the
left, after on the right (before-after-*.png).

The quick loop while editing: keep a Grafana running in one terminal, `check.py --serve`; it shows the files of
dashboards/ as they are. In another: `build.py && visual/check.py --running --pages upwork-db`, about 10 seconds.
"""

import argparse
import contextlib
import hashlib
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import data  # noqa: E402
import door  # noqa: E402
from boards.nav import LINKS, PHONE_TABS  # noqa: E402
from boards.public import PAGES as PUBLIC_PAGES  # noqa: E402

DOWNLOAD = json.loads((ROOT / "DOWNLOAD.json").read_text(encoding="utf-8"))
IMAGE = ("grafana/grafana:" + DOWNLOAD["grafana"]["version"]
         + "@sha256:0615ec4fbd4072004b7d86b46ded63013a74b7d6eb1119273dd89e8fa25c13cf")
URL = "http://127.0.0.1:8890"
CONTAINER = "grafana-visual-check"
PHONE_PAGES = [tab.uid for tab in PHONE_TABS]
PUBLIC = {page.uid: door.URL + page.path for page in PUBLIC_PAGES}
PHONES = ((360, 800), (412, 915))
PCS = ((1280, 720), (1536, 830), (1920, 1080))  # a laptop; the owner's screen (1920 px at 125 %); a big window
STRIP_FROM = 1536
FIRST_PANEL_Y = 150  # px on a phone: «Период» and the links above it, in two lines at 412 px and three at 360
WORKERS = 4

# Columns of the PC tables whose value may be cut: names, titles, addresses, whose beginning still says something
# (D-061), and they open in full by a click. Everything else must fit.
CUT_OK = {"Страница", "Название", "Подробно", "Вакансия", "Заказ", "Проект", "Гиг", "Продавец", "Заказчик", "Категория",
          "Где найден", "Фраза", "Место"}
# Tables that scroll sideways by design: «Базы» shows every column of a table as it is; the three columns of
# «Сейчас» are made for 1536 px.
WIDE_OK = {("databases", 1280), ("databases", 1536), ("databases", 1920), ("now", 1280)}

# What the browser measures. Grafana draws a table in its own scrolling box, so a table can be cut while the page
# is not; a title is cut by an ellipsis.
MEASURE = """() => {
  const panels = [...document.querySelectorAll('section[data-testid^="data-testid Panel header"]')];
  const title = p => p.dataset.testid.replace('data-testid Panel header ', '');
  const wide = e => e.scrollWidth > e.clientWidth + 1;
  const cut = c => {
    if (!c.innerText.trim()) return false;
    const text = document.createRange();
    text.selectNodeContents(c);
    const inner = text.getBoundingClientRect(), box = c.getBoundingClientRect();
    return inner.right > box.right + 1 || inner.top < box.top || inner.bottom > box.bottom || wide(c)
      || [...c.querySelectorAll('*')].some(wide);
  };
  const cutColumns = p => {
    const heads = {};
    p.querySelectorAll('[role="columnheader"]').forEach(h => { heads[h.ariaColIndex] = h.innerText.trim(); });
    const cells = [...p.querySelectorAll('[role="gridcell"], [role="columnheader"]')].filter(cut);
    return [...new Set(cells.map(c => (c.role === 'columnheader' ? 'header ' : '') + (heads[c.ariaColIndex] || '')))];
  };
  // Texts of a panel that lie over each other, but for tables (cutColumns) and what is scrolled out of view.
  const overlaps = p => {
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT), found = [];
    while (walker.nextNode()) {
      const node = walker.currentNode, e = node.parentElement;
      if (!node.data.trim() || e.closest('[role="grid"], svg, button, thead') || !e.checkVisibility()) continue;
      const range = document.createRange();
      range.selectNodeContents(node);
      if (e.clientWidth === 1) continue;  // a text for screen readers only
      for (const line of range.getClientRects()) found.push([node, line]);
    }
    for (let i = 0; i < found.length; i++) for (let j = i + 1; j < found.length; j++) {
      const [a, r] = found[i], [b, q] = found[j];
      if (a !== b && Math.min(r.right, q.right) - Math.max(r.left, q.left) > 2
          && Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top) > 5) return `${a.data.trim()} / ${b.data.trim()}`;
    }
    return null;
  };
  return {
    titles: panels.map(title),
    firstY: Math.min(...panels.map(p => p.getBoundingClientRect().top)),
    bottom: Math.max(...panels.map(p => p.getBoundingClientRect().bottom)),
    pageWidth: document.documentElement.scrollWidth,
    errors: panels.filter(p => p.querySelector('[data-testid*="Panel status error"]')).map(title),
    empty: panels.filter(p => /No data|Нет данных|нет данных за|Field not found/.test(p.innerText)).map(title),
    cutTitles: panels.filter(p => [...p.querySelectorAll('h2')].some(wide)).map(title),
    wideTables: panels.filter(p => [...p.querySelectorAll('[role="grid"]')].some(wide)).map(title),
    cutCells: Object.fromEntries(panels.map(p => [title(p), cutColumns(p)]).filter(([, c]) => c.length)),
    overlaps: panels.map(p => [title(p), overlaps(p)]).filter(([, o]) => o).map(([t, o]) => `${t} (${o})`),
    grids: panels.filter(p => p.querySelector('[role="grid"]')).length,
  };
}"""
LINK_LINES = """titles => new Set([...document.querySelectorAll('a')]
  .filter(a => !a.closest('section') && titles.includes(a.innerText.trim())).map(a => Math.round(a.getBoundingClientRect().top))).size"""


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


def site(folder, dashboards):
    """The pages of `dashboards` and the sources, whose databases are the invented ones."""
    (folder / "site").mkdir()
    for part in ("dashboards", "datasources"):
        shutil.copytree(ROOT / "provisioning" / part, folder / "site/provisioning" / part)
    shutil.copy(ROOT / "grafana.ini", folder / "site")
    (folder / "site/dashboards").mkdir()  # the pages are mounted here
    (folder / "db").mkdir()
    data.databases(folder / "db")
    # The databases stand where the sources look for them: D:/... is a folder beside Grafana here. So the pages carry
    # the paths of the PC, and door.py sees whether a guest gets them.
    for line in (ROOT / "provisioning/datasources/sqlite.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("      path: "):
            place = folder / "site" / line.split(": ", 1)[1]
            place.parent.mkdir(parents=True, exist_ok=True)
            (folder / "db" / place.name).rename(place)
    return ["--volume", f"{folder}/site:/site", "--volume", f"{dashboards}:/site/dashboards:ro",
            "--volume", f"{folder}/plugins:/plugins:ro"]


def start(volumes):
    subprocess.run(["docker", "run", "--detach", "--rm", "--name", CONTAINER, "--network", "host", *volumes,
                    "--workdir", "/site", "--entrypoint", "grafana", IMAGE,
                    "server", "--homepath", "/usr/share/grafana", "--config", "/site/grafana.ini",
                    "cfg:security.admin_password=visual-check",  # publish.py switches the public pages on
                    "cfg:paths.data=/tmp/data", "cfg:paths.logs=/tmp/logs", "cfg:paths.plugins=/plugins",
                    "cfg:paths.provisioning=/site/provisioning"], check=True, stdout=subprocess.DEVNULL)
    for _ in range(90):
        try:
            with urllib.request.urlopen(f"{URL}/api/dashboards/uid/m-now", timeout=2):
                return
        except OSError:
            time.sleep(1)
    raise SystemExit("Grafana did not start")


@contextlib.contextmanager
def grafana(dashboards):
    """A Grafana with the pages of a folder and invented data, as long as the block runs."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        plugin(folder)
        volumes = site(folder, dashboards)
        subprocess.run(["chmod", "-R", "a+rwX", name], check=True)  # the container has a user of its own
        servers = data.servers()
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            start(volumes)
            yield
        finally:
            subprocess.run(["docker", "stop", "--time", "2", CONTAINER], stdout=subprocess.DEVNULL)
            for server in servers:
                server.shutdown()
                server.server_close()


def flat(panels):
    """The panels of a page with those of its collapsed rows, without the rows themselves."""
    for p in panels:
        if p["type"] != "row":
            yield p
        yield from flat(p.get("panels", []))


def visit(browser, dashboards, uid, size, picture, address):
    """Open a page, its collapsed rows too, and take its picture: the context, the page and what was measured. The
    window is as tall as the page: Grafana draws only the panels in view."""
    board = json.loads((dashboards / f"{uid}.json").read_text(encoding="utf-8"))
    panels = list(flat(board["panels"]))
    phone = {"device_scale_factor": 2, "is_mobile": True, "has_touch": True} if size in PHONES else {}
    height = sum(p["gridPos"]["h"] for p in panels) * 38 + 400
    context = browser.new_context(viewport={"width": size[0], "height": height}, locale="ru-RU",
                                  timezone_id="Europe/Kyiv", **phone)
    page = context.new_page()
    page.goto(address)
    for row in (p["title"] for p in board["panels"] if p.get("collapsed")):
        page.get_by_text(row, exact=True).click()
        page.wait_for_timeout(300)
    # Until every panel and table is there and none waits for its first answer; a page that never settles is
    # measured as is.
    tables = sum(p["type"] == "table" for p in panels)
    for _ in range(40):
        page.wait_for_timeout(500)
        seen = page.evaluate(MEASURE)
        if len(seen["titles"]) == len(panels) and seen["grids"] == tables and not seen["empty"]:
            break
    page.wait_for_timeout(1000)
    seen = page.evaluate(MEASURE)
    page.screenshot(path=picture, clip={"x": 0, "y": 0, "width": size[0], "height": min(height, seen["bottom"] + 8)})
    return context, page, panels, seen


def check_page(uid, size, out):
    """The problems of one page at one size, as texts."""
    from axe_playwright_python.sync_playwright import Axe
    from playwright.sync_api import sync_playwright
    phone, public = size in PHONES, uid in PUBLIC
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("VISUAL_CHROMIUM"))
        context, page, panels, seen = visit(browser, ROOT / "dashboards", uid, size, out / f"{uid}-{size[0]}.png",
                                            PUBLIC.get(uid, f"{URL}/d/{uid}?kiosk"))
        found = []
        expected = sorted(p["title"] for p in panels if "$" not in p["title"])
        missing = [title for title in expected if title not in seen["titles"]]
        if missing or len(seen["titles"]) != len(panels):
            found.append(f"{len(seen['titles'])} panels of {len(panels)}, missing: {missing}")
        if seen["pageWidth"] > size[0]:
            found.append(f"the page is {seen['pageWidth']} px wide")
        tables = sum(p["type"] == "table" for p in panels)
        if seen["grids"] != tables:
            found.append(f"{seen['grids']} tables found for {tables} on the page: the check no longer sees them")
        if phone and (seen["firstY"] is None or seen["firstY"] > FIRST_PANEL_Y):
            found.append(f"the first panel starts at {seen['firstY']} px")
        if not phone and not public and size[0] >= STRIP_FROM:
            lines = page.evaluate(LINK_LINES, [link["title"] for link in LINKS])
            if lines != 1:
                found.append(f"the links take {lines} lines")
        if (uid, size[0]) in WIDE_OK:
            seen["wideTables"], seen["cutCells"] = [], {}
        found += [f"{what}: {', '.join(seen[key])}" for key, what in (
            ("errors", "panels with an error"), ("empty", "panels without data"), ("cutTitles", "cut titles"),
            ("overlaps", "texts over each other"), ("wideTables", "tables wider than their panel")) if seen[key]]
        for title, columns in seen["cutCells"].items():
            columns = [c for c in columns if phone or c not in CUT_OK]
            if columns:
                found.append(f"cut text: {title}: {', '.join(columns)}")
        axe = Axe().run(page, context="section", options={"runOnly": ["color-contrast"]})
        for violation in axe.response["violations"]:
            found += [f"contrast: {node['target'][0]} {node['any'][0]['message']}" for node in violation["nodes"]]
        context.close()
        browser.close()
    return found


def take(dashboards, uid, size, picture):
    """The picture alone, of a page as it was: a public one straight from Grafana, the proxy runs only for the new pages."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("VISUAL_CHROMIUM"))
        visit(browser, dashboards, uid, size, picture, f"{URL}/d/{uid}?kiosk")
        browser.close()


def join(before, after, picture):
    """Two pictures side by side, drawn by the browser."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("VISUAL_CHROMIUM"))
        page = browser.new_page()
        html = picture.with_suffix(".html")
        html.write_text("<body style='margin:0;display:inline-flex;gap:24px;align-items:flex-start;background:#fff;"
                        "font:28px sans-serif'>" + "".join(f"<div>{name}<br><img src='{path.name}'></div>" for name, path in (
                            ("before", before), ("after", after))), encoding="utf-8")
        page.goto(html.resolve().as_uri())
        page.locator("body").screenshot(path=picture)
        html.unlink()
        browser.close()


def pages_at(ref, folder):
    """The generated pages of a commit, in `folder`; the uids of the pages that are different now."""
    prefix = subprocess.run(["git", "rev-parse", "--show-prefix"], cwd=ROOT, check=True, capture_output=True,
                            text=True).stdout.strip()
    names = subprocess.run(["git", "ls-tree", "--full-tree", "--name-only", f"{ref}:{prefix}dashboards"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.split()
    changed = []
    for name in names:
        old = subprocess.run(["git", "show", f"{ref}:{prefix}dashboards/{name}"], cwd=ROOT, check=True,
                             capture_output=True).stdout
        (folder / name).write_bytes(old)
        now = ROOT / "dashboards" / name
        if now.exists() and json.loads(now.read_text(encoding="utf-8")) != json.loads(old):
            changed.append(name.removesuffix(".json"))
    return changed


def sizes(uid):
    return PHONES + PCS if uid in PUBLIC else PHONES if uid in PHONE_PAGES else PCS


def report(problems):
    for where, found in problems.items():
        print(("ERR " if found else "ok  ") + where)
        for text in found:
            print(f"    {text}")
            if os.environ.get("GITHUB_ACTIONS"):
                print(f"::error::{where}: {text}")
    return 1 if any(problems.values()) else 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("visual-out"))
    parser.add_argument("--pages", help="only these uids, by commas")
    parser.add_argument("--before", metavar="REF", help="also join the changed pages with how they look at REF")
    parser.add_argument("--serve", action="store_true", help="only keep the Grafana running, until Ctrl+C")
    parser.add_argument("--running", action="store_true", help="use the Grafana that --serve keeps")
    args = parser.parse_args(argv)
    if args.serve:
        with grafana(ROOT / "dashboards"), contextlib.suppress(KeyboardInterrupt):
            print(f"{URL}/d/now?kiosk", flush=True)
            threading.Event().wait()
        return 0
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    every = sorted(path.stem for path in (ROOT / "dashboards").glob("*.json"))
    uids = args.pages.split(",") if args.pages else every
    if set(uids) - set(every):
        raise SystemExit(f"no such pages: {', '.join(sorted(set(uids) - set(every)))}")
    shots = []
    # spawn: forked workers would inherit the stand-ins' ports of --before and keep them taken for the second Grafana
    spawn = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(WORKERS, mp_context=spawn) as pool, tempfile.TemporaryDirectory() as name:
        if args.before:
            old = Path(name)
            shots = [(uid, PHONES[1] if uid in PHONE_PAGES else PCS[1])
                     for uid in pages_at(args.before, old) if uid in uids]
            old.chmod(0o755)
            if shots:
                with grafana(old):
                    done = [pool.submit(take, old, uid, size, out / f"before-{uid}.png") for uid, size in shots]
                    for one in done:
                        one.result()
        public = set(uids) & set(PUBLIC)
        with (contextlib.nullcontext() if args.running else grafana(ROOT / "dashboards"),
              door.door() if public else contextlib.nullcontext() as log):
            checks = {f"{uid} {size[0]}×{size[1]}": pool.submit(check_page, uid, size, out)
                      for uid in uids for size in sizes(uid)}
            problems = {where: check.result() for where, check in checks.items()}
            if public:
                problems["the proxy of the public pages"] = door.problems(log)
        for uid, size in shots:
            before = out / f"before-{uid}.png"
            join(before, out / f"{uid}-{size[0]}.png", out / f"before-after-{uid}.png")
            before.unlink()
    return report(problems)


if __name__ == "__main__":
    raise SystemExit(main())
