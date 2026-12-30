"""Offline checks of the Grafana configuration (D-032, D-033, D-034, D-038, D-040). No Grafana, no databases opened.

    python -X utf8 -B -m unittest discover -s earnings/fl-parsing/grafana-demo -p test_build.py
"""
import functools
import json
import re
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from boards import (collection, fiverr, freelancehunt, nav, phone, platforms, public, site, trends_branches, trends_finds,  # noqa: E402
                    upwork)
from boards.collection import PAUSED_SOURCES  # noqa: E402
from boards.grafana import PERIODS, REFRESH_INTERVALS, all_panels  # noqa: E402
from boards.nav import LINKS, PC_PAGE, PHONE_TABS, TABS  # noqa: E402
from boards.platforms import PAUSED, PLATFORMS, journal  # noqa: E402
from boards.site import render  # noqa: E402
from boards.sql import NBSP, dated, rowid_since, when_sql  # noqa: E402
from boards.trends_map import TREND_DAY, daily  # noqa: E402
import manage  # noqa: E402
import publish  # noqa: E402

WRITES = re.compile(r"\b(INSERT|UPDATE\s+\w+\s+SET|DELETE\s+FROM|REPLACE\s+INTO|CREATE|DROP|ALTER|ATTACH|DETACH|"
                    r"VACUUM|REINDEX|ANALYZE|BEGIN|COMMIT)\b|\bPRAGMA\s+\w+\s*=", re.IGNORECASE)


PHONE_BOARDS = tuple(f"dashboards/{tab.uid}.json" for tab in PHONE_TABS)
BOARDS = tuple(f"dashboards/{tab.uid}.json" for tab in TABS) + PHONE_BOARDS
PUBLIC_BOARDS = tuple(f"dashboards/{page.uid}.json" for page in public.PAGES)
PLATFORM_PAGES = {"fiverr-db": ("База Fiverr", "fiverr"), "upwork-db": ("База Upwork", "upwork"),
                  "fh-db": ("База Freelancehunt", "freelancehunt")}
REMOVED_BUS_RULES = {"collector-tasks", "collector-captcha", "collector-gateway", "collector-incidents",
                     "collector-silent", "collector-fatal"}


@functools.cache
def texts():
    """The generated files, built once per run: every test reads them, none changes them."""
    return render()


@functools.cache
def rendered():
    return {name: json.loads(text.split("\n", 1)[1] if name.endswith(".yaml") else text)
            for name, text in texts().items()}


def queries():
    """Every SQL text Grafana will run: panels, annotations, variables, alert rules."""
    rendered_files = rendered()
    for name in BOARDS + PUBLIC_BOARDS:
        board = rendered_files[name]
        for panel in all_panels(board):
            for t in panel.get("targets", []):
                if "queryText" in t:
                    yield f"{name} panel {panel['title']}", t["queryText"]
        for a in board["annotations"]["list"]:
            if "target" in a:
                yield f"{name} annotation {a['name']}", a["target"]["queryText"]
        for v in board["templating"]["list"]:
            if v.get("type") == "query":
                yield f"{name} variable {v['name']}", v["query"]
    for group in rendered_files["provisioning/alerting/rules.yaml"]["groups"]:
        for rule in group["rules"]:
            for d in rule["data"]:
                if "queryText" in d["model"]:
                    yield f"rule {rule['title']}", d["model"]["queryText"]


class BuildTest(unittest.TestCase):
    def test_generated_files_are_current(self):
        for name, text in texts().items():
            self.assertEqual((ROOT / name).read_text(encoding="utf-8"), text, f"{name}: run build.py")

    def test_sql_only_reads(self):
        found = list(queries())
        self.assertGreater(len(found), 40)
        for where, sql in found:
            self.assertIsNone(WRITES.search(sql), where)

    def test_event_bus_removed(self):
        # D-042: no dashboard, link, annotation, variable or rule reads the event bus; provisioning deletes
        # its datasource and its six rules, and no board file of it is left.
        files = rendered()
        for name in BOARDS:
            text = json.dumps(files[name], ensure_ascii=False)
            self.assertNotIn('"uid": "bus"', text, name)
            self.assertNotIn("8880", text, name)
            self.assertNotIn("/d/telemetry", text, name)
        rules = files["provisioning/alerting/rules.yaml"]
        self.assertEqual({d["uid"] for d in rules["deleteRules"]}, REMOVED_BUS_RULES)
        self.assertFalse(any(r["uid"] in REMOVED_BUS_RULES for g in rules["groups"] for r in g["rules"]))
        self.assertFalse((ROOT / "dashboards/bus.json").exists())
        self.assertFalse((ROOT / "dashboards/telemetry.json").exists())
        text = (ROOT / "provisioning/datasources/sqlite.yaml").read_text(encoding="utf-8")
        self.assertNotIn("events.sqlite", text)
        self.assertIn("deleteDatasources:\n  - name: Шина событий", text)

    def test_all_values_are_sql_literals(self):
        # Grafana pastes a custom All value as is, without the :sqlstring quoting.
        for name in BOARDS:
            for v in rendered()[name]["templating"]["list"]:
                if "allValue" in v:
                    self.assertRegex(v["allValue"], r"^'[^']*'$", f"{name} variable {v['name']}")

    def test_alert_rules(self):
        # D-034: rules on the databases; the six telemetry rules on the bus went with it (D-042).
        groups = {g["name"]: g["rules"] for g in rendered()["provisioning/alerting/rules.yaml"]["groups"]}
        self.assertEqual(sorted(groups), ["Сбор: базы"])
        self.assertEqual({r["labels"]["source"] for r in groups["Сбор: базы"]}, {"databases"})
        self.assertEqual([r["data"][0]["datasourceUid"] for r in groups["Сбор: базы"]], [p["id"] for p in PLATFORMS])
        rules = [r for g in groups.values() for r in g]
        self.assertEqual(len({r["uid"] for r in rules}), 3)
        for r in rules:
            self.assertEqual(r["annotations"]["__dashboardUid__"], "collection")
            self.assertEqual(r["noDataState"], "OK")
        # D-049 paused the rules while the databases were replaced; D-050 runs them on the new databases.
        self.assertEqual({r["data"][0]["datasourceUid"] for r in rules if r["isPaused"]}, PAUSED_SOURCES)
        self.assertEqual(PAUSED_SOURCES, set(PAUSED))  # D-075

    def test_verdict_by_databases_does_not_read_telemetry(self):
        # D-034: the verdict panel reads only the platform databases.
        board = rendered()["dashboards/collection.json"]
        panels = {p["title"]: p for p in board["panels"]}
        self.assertEqual([t["datasource"]["uid"] for t in panels["Сбор по базам площадок"]["targets"]],
                         [*(p["id"] for p in PLATFORMS), "trends"])
        self.assertNotIn("Ошибки сборщиков за час", panels)
        self.assertIn("неполный", panels["Что учитывает вердикт"]["options"]["content"])

    def test_regexp_matchers_use_slashes(self):
        # Grafana reads a pattern without /.../ as ^pattern$, so "^Неудачных" would match nothing.
        for name in BOARDS:
            for panel in all_panels(rendered()[name]):
                for o in panel.get("fieldConfig", {}).get("overrides", []):
                    if o["matcher"]["id"] == "byRegexp":
                        self.assertRegex(o["matcher"]["options"], r"^/.*/$", f"{name}: {panel['title']}")

    def test_datasources_read_only(self):
        text = (ROOT / "provisioning/datasources/sqlite.yaml").read_text(encoding="utf-8")
        paths = re.findall(r"^\s+path: (.+)$", text, re.MULTILINE)
        options = re.findall(r"^\s+pathOptions: (.+)$", text, re.MULTILINE)
        prefixes = re.findall(r"^\s+pathPrefix: (.+)$", text, re.MULTILINE)
        self.assertEqual(len(paths), 4)
        # D-050: the platforms' relational databases.
        self.assertEqual(paths[:3], [f"D:/coding-agents/earnings/headless/fl-curiosity.data/results/{p}.sqlite"
                                     for p in ("freelancehunt", "fiverr", "upwork")])
        self.assertEqual(len(options), 4)
        # D-049: without the file: prefix the driver drops mode=ro, and opening a missing database
        # creates an empty file in the collector's folder.
        self.assertEqual(prefixes, ['"file:"'] * 4)
        for value in options:
            self.assertIn("mode=ro", value)
            self.assertIn("query_only(1)", value)
            self.assertNotIn("immutable", value)
            # D-062: plugins get no TEMP folder, so temporary B-trees must stay in memory.
            self.assertIn("temp_store(2)", value)
        self.assertNotIn("editable: true", text)

    def test_every_tab_builds_its_own_page(self):
        # D-065: TABS is the one list of pages; a page without a tab, or a tab that builds another
        # dashboard, stops the build.
        with mock.patch.dict(site.BUILDERS, {"extra": site.BUILDERS["now"]}):
            with self.assertRaisesRegex(ValueError, r"tabs and pages differ: \['extra'\]"):
                site.dashboards()
        with mock.patch.dict(site.BUILDERS, {"fh-db": site.BUILDERS["now"]}):
            with self.assertRaisesRegex(ValueError, "the tab fh-db builds the dashboard now"):
                site.dashboards()

    def test_rules_live_in_this_folder(self):
        # D-038: the summary on :8883 and its parsers/growth.py are removed (D-037); the rules moved here.
        self.assertEqual(Path(platforms.__file__).resolve().parent, ROOT / "boards")
        self.assertNotIn("growth", sys.modules)
        self.assertEqual([p["id"] for p in PLATFORMS], ["upwork", "freelancehunt", "fiverr"])
        self.assertTrue(all(journal(p) for p in PLATFORMS))

    def test_telemetry_stack_sources_and_drilldown(self):
        # D-038, D-046: Loki, Prometheus and Tempo of the stack on 127.0.0.1, read only; the three Drilldown
        # apps enabled and recorded in DOWNLOAD.json; the version they compare is not hidden from the
        # anonymous viewer. Logs, traces and metrics link to each other.
        text = (ROOT / "provisioning/datasources/telemetry.yaml").read_text(encoding="utf-8")
        for uid, port in (("loki", 3100), ("prometheus", 9090), ("tempo", 3200)):
            self.assertRegex(text, rf"(?m)^\s+uid: {uid}\n\s+type: {uid}\n\s+access: proxy\n"
                                   rf"\s+url: http://127\.0\.0\.1:{port}$")
        self.assertNotIn("editable: true", text)
        self.assertNotIn("basicAuth", text)
        self.assertRegex(text, r"(?m)^\s+matcherRegex: trace_id\n\s+datasourceUid: tempo\n\s+url: \"\$\$\{__value\.raw\}\"$")
        self.assertRegex(text, r"(?m)^      tracesToLogsV2:\n        datasourceUid: loki$")
        self.assertRegex(text, r"(?m)^      serviceMap:\n        datasourceUid: prometheus$")
        apps = (ROOT / "provisioning/plugins/drilldown.yaml").read_text(encoding="utf-8")
        listed = re.findall(r"(?m)^  - type: (\S+)\n    org_id: 1\n    disabled: false$", apps)
        self.assertEqual(listed, ["grafana-lokiexplore-app", "grafana-metricsdrilldown-app", "grafana-exploretraces-app"])
        download = json.loads((ROOT / "DOWNLOAD.json").read_text(encoding="utf-8"))
        self.assertEqual(sorted(download["drilldown_apps"]["folders"]), sorted(listed))
        ini = (ROOT / "grafana.ini").read_text(encoding="utf-8")
        self.assertRegex(ini, r"(?m)^hide_version = false$")
        links = [link["url"] for link in rendered()["dashboards/collection.json"]["links"]]
        self.assertIn("/a/grafana-lokiexplore-app/explore", links)
        self.assertIn("/a/grafana-metricsdrilldown-app/drilldown", links)
        self.assertFalse([u for u in links if "8883" in u])

    def test_now_is_home_and_live(self):
        # D-040, D-051: «Сейчас» is the home page, refreshes every 5 s (its slowest query, D-060) and has
        # for Upwork the pages from Tempo, counts from Prometheus, what goes into the database from
        # SQLite, the log from Loki. The collectors' services are parser-<platform> (fl-curiosity PR 140).
        ini = (ROOT / "grafana.ini").read_text(encoding="utf-8")
        self.assertIn(f"cfg:dashboards.default_home_dashboard_path={ROOT.as_posix()}/dashboards/now.json",
                      manage.command())
        self.assertRegex(ini, r"(?m)^min_refresh_interval = 1s$")
        board = rendered()["dashboards/now.json"]
        self.assertEqual((board["uid"], board["title"], board["refresh"]), ("now", "Сейчас", "5s"))
        # Links open the pages in kiosk mode: no Grafana menu, full width for the three columns.
        self.assertEqual(LINKS[0]["url"], "/d/now?kiosk")
        self.assertTrue(board["timepicker"]["hidden"], "no panel of «Сейчас» follows the time picker")
        # D-075: a column for Upwork, Google Trends and the gateway, and a line for what is on a pause.
        columns = {x: [p for p in board["panels"] if p["gridPos"]["x"] == x and p["gridPos"]["w"] == 8] for x in (0, 8, 16)}
        paused = board["panels"][-1]
        self.assertEqual(sum(map(len, columns.values())) + 1, len(board["panels"]))
        for x, name in ((0, "Upwork"), (8, "Google Trends"), (16, "Шлюз")):
            self.assertTrue(all(p["title"].startswith(name + ":") for p in columns[x]), name)
            self.assertEqual(sum(p["gridPos"]["h"] for p in columns[x]), paused["gridPos"]["y"])
        self.assertLessEqual(paused["gridPos"]["y"] + paused["gridPos"]["h"], 30)
        self.assertEqual((paused["title"], [t["datasource"]["uid"] for t in paused["targets"]]), ("На паузе", list(PAUSED)))
        pages, counts, feed, log = columns[0]
        self.assertIn('resource.service.name="parser-upwork" && name="collect page"', pages["targets"][0]["query"])
        # PR 154: a page postponed for the gateway is counted apart from the failures, and the queue is what can be
        # taken now, not every pending page.
        by_label = {t["legendFormat"]: t["expr"] for t in counts["targets"]}
        self.assertTrue(all('job="coding-agents/parser-upwork"' in expr for expr in by_label.values()))
        self.assertIn('parser_outcome="postponed"', by_label["отложена"])
        self.assertIn('parser_outcome="retry"', by_label["повтор"])
        self.assertIn('parser_outcome="failed"', by_label["брошена"])
        self.assertIn("parser_queue_ready", by_label["можно собрать"])
        self.assertNotIn("parser_queue_size", " ".join(by_label.values()))
        # D-048: the same feed as the platform's database page, linked from the panel.
        sql = dated(upwork.PAGE.feed, "%H:%M:%S")
        self.assertEqual(feed["targets"][0]["queryText"], sql)
        self.assertEqual(feed["links"], [{"title": upwork.PAGE.title, "url": "/d/upwork-db?kiosk"}])
        page = rendered()["dashboards/upwork-db.json"]
        self.assertIn(sql, [t["queryText"] for p in all_panels(page) for t in p.get("targets", [])])
        self.assertTrue(log["targets"][0]["expr"].startswith('{service_name="parser-upwork"}'))
        self.assertEqual((log["timeFrom"], log["type"]), ("24h", "logs"))  # a third of the page: a long address must wrap
        self.assertEqual({t["datasource"]["uid"] for p in columns[8] for t in p["targets"]}, {"trends"})
        self.assertEqual({t["datasource"]["uid"] for p in columns[16] for t in p["targets"]}, {"prometheus"})

    def test_a_paused_platform_is_not_a_failure(self):
        # D-075: the owner stopped Freelancehunt and Fiverr. They are «на паузе», never «стоит», their pages stay, say
        # so and go last; the rest is judged as before.
        self.assertEqual(set(PAUSED), {"freelancehunt", "fiverr"})
        for p in PLATFORMS:
            sql, resting = collection.db_verdict_sql(p, 0), p["id"] in PAUSED
            self.assertEqual(("'на паузе'" in sql, "'стоит'" in sql), (resting, not resting), p["id"])
            for uid in (*nav.PLATFORM_PAGES[p["id"]], f"public-{p['id']}"):
                first = rendered()[f"dashboards/{uid}.json"]["panels"][:2]
                said = any("Сбор на паузе" in q["options"].get("content", "") for q in first)
                self.assertEqual(said, resting, uid)
        for tabs in (TABS, PHONE_TABS):
            rest = [any(tab.uid in nav.PLATFORM_PAGES[uid] for uid in PAUSED) for tab in tabs]
            self.assertEqual(rest, sorted(rest))
        # What is drawn over time leaves them out: a line at zero looks like a failure.
        charts = {p["title"]: p for p in rendered()["dashboards/collection.json"]["panels"]}
        self.assertEqual([t["datasource"]["uid"] for t in charts["Записи журнала по 10 минут"]["targets"]], ["upwork", "trends"])

    def test_gateway_pages(self):
        # D-075: the public page of the gateway tells how it does, not through which networks, solvers or why it fails.
        for uid in ("gateway", "m-gateway", "public-gateway"):
            text = json.dumps(rendered()[f"dashboards/{uid}.json"], ensure_ascii=False)
            self.assertIn("gateway_requests_total", text)
            for word in ("gateway_route", "gateway_solver", "error_type"):
                self.assertEqual(word in text, uid != "public-gateway", (uid, word))
        text = json.dumps(rendered()["dashboards/public-now.json"], ensure_ascii=False)
        self.assertNotIn("gateway_route", text)

    def test_page_titles_differ(self):
        # Two pages of one title in a folder, and Grafana stops rereading the whole folder: seen 30.12.2026 with «Шлюз».
        titles = [json.loads(text)["title"] if isinstance(text, str) else text["title"]
                  for name, text in rendered().items() if name.startswith("dashboards/")]
        self.assertEqual(sorted(titles), sorted(set(titles)))

    def test_public_addresses_never_change(self):
        self.assertEqual({p.path: int(p.token) for p in public.PAGES}, {
            "/": 1, "/upwork": 2, "/freelancehunt": 3, "/trends": 4, "/fiverr": 5, "/gateway": 6})

    def assert_live_page(self, board, uid, title, source):
        """D-045: a database page reads only its own read-only source, refreshes as often as its queries allow (D-060), opens with a
        plain-words text and a live scheme whose fields all come from the scheme query."""
        self.assertEqual((board["uid"], board["title"], board["refresh"]), (uid, title, board["refresh"]))
        self.assertIn(board["refresh"], REFRESH_INTERVALS)
        self.assertIn(f"/d/{uid}?kiosk", [link["url"] for link in LINKS])
        self.assertEqual(board["templating"]["list"][0]["name"], "period")
        panels = list(all_panels(board))
        self.assertEqual([p["type"] for p in panels[:2]], ["text", "canvas"])
        for p in panels:
            for t in p.get("targets", []):
                self.assertEqual(t["datasource"]["uid"], source, p["title"])
            if p["type"] not in ("row", "text"):
                self.assertTrue(p["description"], p["title"])
        for a in board["annotations"]["list"]:
            if "target" in a:
                self.assertEqual(a["target"]["datasource"]["uid"], source)
        scheme = panels[1]
        sql = scheme["targets"][0]["queryText"]
        elements = scheme["options"]["root"]["elements"]
        names = {e["name"] for e in elements}
        for e in elements:
            field = e["config"]["text"].get("field")
            if field:
                self.assertRegex(sql, rf"AS {field}\b", e["name"])
            for c in e.get("connections", []):
                self.assertIn(c["targetName"], names)
                self.assertRegex(sql, rf"AS {c['color']['field']}\b")

    def test_trends_page(self):
        self.assert_live_page(rendered()["dashboards/trends-db.json"], "trends-db", "База Trends", "trends")
        text = (ROOT / "provisioning/datasources/sqlite.yaml").read_text(encoding="utf-8")
        self.assertIn("path: D:/coding-agents/earnings/headless/google-trends.data/queue/trends.sqlite", text)

    def test_platform_pages(self):
        # D-047: Fiverr, Upwork and Freelancehunt databases drawn like the Trends page; a paused platform last (D-075).
        boards = rendered()
        for uid, (title, source) in PLATFORM_PAGES.items():
            with self.subTest(uid):
                self.assert_live_page(boards[f"dashboards/{uid}.json"], uid, title, source)
        urls = [link["url"] for link in LINKS]
        self.assertEqual([u for u in urls if u.endswith("-db?kiosk")],
                         ["/d/trends-db?kiosk", "/d/upwork-db?kiosk", "/d/fh-db?kiosk", "/d/fiverr-db?kiosk"])
        self.assertTrue(all(u.endswith("?kiosk") for u in urls if u.startswith("/d/")))

    def test_header_controls_really_control(self):
        # The user: a control in the page header either really controls something or is absent. Annotation
        # switches are hidden (the bands stay drawn); a shown variable is read by a panel, and the list «Период»
        # (D-060) changes at least one panel that follows time.
        uses_range = re.compile(r"\$__(from|to|timeFilter|range|interval|rate_interval)\b|\(\$__from/1000\)")
        for name in BOARDS:
            board = rendered()[name]
            with self.subTest(name):
                for a in board["annotations"]["list"]:
                    self.assertTrue(a.get("hide"), a["name"])
                panels = [p for p in all_panels(board) if p["type"] != "row"]
                texts = [p["title"] + " " + p.get("timeFrom", "") + " " + json.dumps(p.get("targets", []), ensure_ascii=False)
                         for p in panels]
                if any(v["name"] == "period" for v in board["templating"]["list"]):
                    self.assertTrue(any(p.get("timeFrom") == "$period" and (uses_range.search(t) or p["type"] in (
                        "timeseries", "state-timeline", "heatmap", "logs")) for p, t in zip(panels, texts)),
                        "Период changes nothing")
                for v in board["templating"]["list"]:
                    if v.get("hide", 0) != 2:
                        self.assertTrue(any(re.search(rf"\$\{{?{v['name']}\b", t) for t in texts), v["name"])

    def test_fixed_periods_and_refresh(self):
        # D-060: no page shows Grafana's time picker (it always offers a custom range); a page whose panels
        # follow time has the list «Период» of fixed periods without a custom value, its panels take their
        # window from it, the page spans the longest period and its annotations read the chosen one. Every page
        # refreshes at an interval Grafana's timer accepts (it starts no timer for one missing from the list);
        # «База Trends» and «База Upwork», fast enough, every second.
        values = [value for _, value in PERIODS]
        for name in BOARDS:
            board = rendered()[name]
            with self.subTest(name):
                self.assertTrue(board["timepicker"]["hidden"])
                self.assertIn(board["refresh"], board["timepicker"]["refresh_intervals"])
                if board["uid"] in ("trends-db", "upwork-db"):
                    self.assertEqual(board["refresh"], "1s")
                period = [v for v in board["templating"]["list"] if v["name"] == "period"]
                if not period:
                    continue
                [period] = period
                self.assertEqual((period["type"], period["label"], period["allowCustomValue"], period["hide"]),
                                 ("custom", "Период", False, 0))
                self.assertEqual([o["value"] for o in period["options"]], values)
                self.assertIn(period["current"]["value"], values)
                self.assertEqual(board["time"]["from"], "now-" + values[-1])
                for p in all_panels(board):
                    if p["type"] not in ("row", "text", "alertlist"):
                        self.assertTrue(p.get("timeFrom"), p["title"])
                for a in board["annotations"]["list"][1:]:
                    self.assertNotIn("$__from", a["target"]["queryText"], a["name"])
                    self.assertIn("'${period}'", a["target"]["queryText"], a["name"])

    def test_columns_fit_their_table(self):
        # D-061, the user: only the needed columns, each as wide as its longest value or its header, and none
        # behind the right edge. The fixed widths and minimum widths of a table fit its inside at 1536 px in kiosk
        # mode (measured: a panel 8 wide is 463 px inside, 10 wide 578, 12 wide 712, 14 wide 823). The
        # title of a table takes what is left, and its minimum width counts (D-073).
        inside = {8: 463, 10: 578, 12: 712, 14: 823}
        titles = ("страницы сейчас", "последние сбои", "что пишется в базу", "Что сборщик делает прямо сейчас",
                  "только что")
        checked = 0
        for name in set(BOARDS) - set(PHONE_BOARDS):  # the phone pages: test_phone_pages
            for p in all_panels(rendered()[name]):
                if p["type"] != "table" or not any(t in p["title"] for t in titles):
                    continue
                widths = {}
                for o in p["fieldConfig"]["overrides"]:
                    props = {x["id"]: x["value"] for x in o["properties"]}
                    if props.get("custom.hidden"):
                        continue
                    if "custom.width" in props or "custom.minWidth" in props:
                        widths[o["matcher"]["options"]] = props.get("custom.width", props.get("custom.minWidth"))
                total = sum(widths.values())
                with self.subTest(f"{name}: {p['title']}"):
                    self.assertLessEqual(total, inside[p["gridPos"]["w"]], widths)
                checked += 1
        self.assertEqual(checked, 2 + 3 + 3 + 3)  # «Сейчас», last failures, feeds, fresh items
        now = rendered()["dashboards/now.json"]
        for p in now["panels"]:
            if p["title"].endswith("страницы сейчас"):
                self.assertNotIn("Новых", json.dumps(p, ensure_ascii=False))  # the outcome says new or unchanged
        for sql in (fiverr.FEED_SQL, upwork.FEED_SQL, freelancehunt.FEED_SQL):
            self.assertNotIn('"Назад"', sql)  # the time says it
            self.assertNotIn('"URL"', sql)  # the name opens the page
        self.assertNotIn('"Страна"', fiverr.NEW_GIGS_SQL)
        self.assertNotIn('"Опубликован"', upwork.NEW_JOBS_SQL)

    def test_phone_pages(self):
        # D-072: pages of their own for a phone. One column without the live scheme and rows, every table's fixed
        # columns leave at least 80 px of a 360 px screen to the column that wraps, legends under the chart. The
        # links: the other phone pages and the PC page; the PC pages link to the first phone page. How the pages
        # look is checked by visual/check.py.
        pages = {tab.uid for tab in TABS}
        phones = [f"/d/{tab.uid}?kiosk" for tab in PHONE_TABS]
        self.assertEqual(LINKS[-1]["url"], phones[0])
        self.assertFalse(set(phones[1:]) & {link["url"] for link in LINKS})
        self.assertEqual(set(PC_PAGE), {tab.uid for tab in PHONE_TABS})
        self.assertLessEqual(set(PC_PAGE.values()), pages)
        for name, tab in zip(PHONE_BOARDS, PHONE_TABS):
            board = rendered()[name]
            self.assertEqual([link["url"] for link in board["links"]],
                             [url for url in phones if url != f"/d/{tab.uid}?kiosk"] + [f"/d/{PC_PAGE[tab.uid]}?kiosk"])
            for p in board["panels"]:
                with self.subTest(f"{name}: {p['title']}"):
                    self.assertEqual((p["gridPos"]["x"], p["gridPos"]["w"]), (0, 24))
                    self.assertNotIn(p["type"], ("row", "canvas"))
                    self.assertTrue(p["description"] or p["title"] == "На паузе")
                    if p["type"] == "timeseries":
                        self.assertEqual(p["options"]["legend"]["placement"], "bottom")
                    if p["type"] == "table":
                        widths = [x["value"] for o in p["fieldConfig"]["overrides"] for x in o["properties"]
                                  if x["id"] == "custom.width"]
                        self.assertLessEqual(sum(widths) + 80, phone.WIDTH)

    def test_public_pages(self):
        # D-074: Grafana's public dashboards run only saved queries, without variables, and a guest gets every column
        # of an answer. How the proxy lets them out is checked by stack/test_stack.py and visual/door.py.
        for page in public.PAGES:
            board = rendered()[f"dashboards/{page.uid}.json"]
            with self.subTest(page.uid):
                self.assertEqual((board["templating"]["list"], board["links"]), ([], []))
                self.assertTrue(all(a.get("builtIn") for a in board["annotations"]["list"]))
                text = json.dumps(board, ensure_ascii=False)
                self.assertNotIn("/d/", text)
                self.assertNotIn("$period", text)
                for p in all_panels(board):
                    for t in p.get("targets", ()):
                        self.assertIn(t["datasource"]["type"], ("prometheus", "frser-sqlite-datasource"), p["title"])
        self.assertNotIn('AS "Сколько", url', json.dumps(rendered()["dashboards/public-fiverr.json"], ensure_ascii=False))
        for tab in (*TABS, *PHONE_TABS):  # a page about the guests is not for guests
            self.assertNotIn(tab.uid, {page.uid for page in public.PAGES})

    def test_publish_repairs_the_public_dashboards(self):
        _, second, *rest = public.PAGES
        made = [{"uid": p.uid, "dashboardUid": p.uid, "accessToken": p.token, **publish.WANTED} for p in public.PAGES]
        self.assertEqual(publish.changes(made), [])
        self.assertEqual([m for m, *_ in publish.changes([])], ["POST"] * len(public.PAGES))
        foreign = {**made[0], "uid": "x", "dashboardUid": "now"}
        off = {**made[1], "isEnabled": False}
        moved = {**made[2], "accessToken": "f" * 32}
        self.assertEqual([(m, path.split("/")[4]) for m, path, _ in publish.changes([made[0], foreign, off, moved, *made[3:]])],
                         [("DELETE", "now"), ("PATCH", second.uid), ("DELETE", rest[0].uid), ("POST", rest[0].uid)])

    def test_phone_titles_get_places_to_wrap(self):
        # Grafana cuts a word longer than its column: a title joined by / or _ is spread into words.
        import sqlite3
        db = sqlite3.connect(":memory:")
        for title, shown in (("HTML/CSS/React shop", "HTML / CSS / React shop"), ("a / b", "a / b"),
                             ("module_for_shop", "module for shop"), ("Логотип", "Логотип")):
            self.assertEqual(db.execute(f"SELECT {phone.worded_sql('?')}", (title,)).fetchone()[0], shown)

    def test_records_of_other_days_show_the_date(self):
        # On 27.12.2026 a gig of 14.12 showed only «20:53» and looked like today's (#29); on the PC too (D-073).
        import sqlite3
        import time
        db = sqlite3.connect(":memory:")
        now = int(time.time())

        def shown(at):
            return db.execute(f"SELECT {when_sql('%H:%M')} FROM (SELECT ? AS time)", (at,)).fetchone()[0]

        self.assertRegex(shown(now), r"^\d\d:\d\d$")
        old = now - 13 * 86400
        self.assertEqual(shown(old), time.strftime("%d.%m", time.localtime(old)))
        for name in BOARDS:
            for p in all_panels(rendered()[name]):
                feed = "только что" in p["title"] or "прямо сейчас" in p["title"] or "что пишется" in p["title"]
                for t in p.get("targets", ()) if p["type"] == "table" else ():
                    if feed or (name in PHONE_BOARDS and "SELECT time" in str(t.get("queryText", ""))):
                        self.assertIn('AS "Когда"', t["queryText"], f"{name}: {p['title']}")

    def test_no_coloured_cell_backgrounds(self):
        # axe-core: Grafana writes white text on a coloured cell, 2.1:1 on green where WCAG AA needs 4.5:1.
        # Cells colour their text instead.
        for name in BOARDS:
            self.assertNotIn('"color-background"', json.dumps(rendered()[name]), name)

    def test_trends_branches_and_finds_pages(self):
        # D-052: two more Trends pages, read only from trends.sqlite, in kiosk links, without a time picker.
        boards = rendered()
        urls = [link["url"] for link in LINKS]
        for uid, title in (("trends-branches", "Ветки Trends"), ("trends-finds", "Находки Trends")):
            with self.subTest(uid):
                board = boards[f"dashboards/{uid}.json"]
                self.assertEqual((board["uid"], board["title"]), (uid, title))
                self.assertIn(f"/d/{uid}?kiosk", urls)
                self.assertTrue(board["timepicker"]["hidden"])
                for p in all_panels(board):
                    if p["type"] != "row":
                        self.assertTrue(p["description"], p["title"])
                    for t in p.get("targets", []):
                        self.assertEqual(t["datasource"]["uid"], "trends", p["title"])
        self.assertEqual(urls.index("/d/trends-branches?kiosk"), urls.index("/d/upwork-db?kiosk") + 1)
        phrase = boards["dashboards/trends-finds.json"]["templating"]["list"][0]
        self.assertEqual((phrase["name"], phrase["hide"], phrase["datasource"]["uid"]), ("phrase", 2, "trends"))

    def test_collector_pages_show_gateway_captchas(self):
        # Issue #21: each collector page shows the gateway's CAPTCHA solves for its own site and the cost estimate.
        for site in ("fiverr", "upwork", "freelancehunt"):
            panels = {p["title"]: p for p in all_panels(rendered()[f"dashboards/collector-{site}.json"])}
            exprs = " ".join(t["expr"] for title, p in panels.items() if "капч" in title.lower() for t in p["targets"])
            self.assertIn(f'gateway_captcha_solves_total{{gateway_site="{site}"}}', exprs)
            self.assertIn(f'gateway_captcha_cost.*_total", gateway_site="{site}"', exprs)

    def test_files_by_place_on_layout_8(self):
        # Issue #19: the collectors' layout 8 (fl-curiosity ADR-0018) says in file_place where a downloaded file
        # is; no row means only on the PC. Tables as the collector creates them; two URLs share one content.
        import sqlite3
        from boards.platform_db import FILES_SQL, LAYOUT
        self.assertEqual(LAYOUT, 8)
        db = sqlite3.connect(":memory:")
        db.executescript("""
            CREATE TABLE files(url TEXT PRIMARY KEY, sha256 TEXT NOT NULL, path TEXT NOT NULL, bytes INTEGER NOT NULL,
              content_type TEXT NOT NULL, downloaded_at TEXT NOT NULL) WITHOUT ROWID;
            CREATE TABLE file_place(sha256 TEXT PRIMARY KEY, location TEXT NOT NULL
              CHECK(location IN ('local','outbox','cloud')), path TEXT NOT NULL, remote TEXT, bytes INTEGER NOT NULL,
              placed_at TEXT NOT NULL) WITHOUT ROWID;
            INSERT INTO files VALUES ('u1', 's1', 's1.jpg', 100, 'image/jpeg', '2026-12-14T06:00:00Z'),
              ('u2', 's1', 's1.jpg', 100, 'image/jpeg', '2026-12-14T06:00:00Z'),
              ('u3', 's2', 's2.mp4', 50, 'video/mp4', '2026-12-14T06:00:00Z'),
              ('u4', 's3', 's3.png', 70, 'image/png', '2026-12-14T06:00:00Z');
            INSERT INTO file_place VALUES ('s1', 'cloud', 'a/01.jpg', 'gdrive:x/fiverr', 100, '2026-12-14T06:40:00Z'),
              ('s2', 'outbox', 'a/02.mp4', NULL, 50, '2026-12-14T06:41:00Z');
        """)
        rows = [(where, n, b) for _, where, n, b, _ in db.execute(FILES_SQL)]
        self.assertEqual(rows, [("на диске ПК", 1, None), ("ждёт выгрузки", 1, 50), ("на Google Диске", 1, 100)])
        for module in (fiverr, freelancehunt, upwork):
            self.assertIn("file_place", dict(module.TABLES))

    def test_trends_tree_and_finds_sql(self):
        # The tree and the finds on a small trends.sqlite in memory, with the collector's own schema:
        # seed -> a -> a1 -> a11, a -> a2, seed -> b; b also leads to a1; a2's newer decision says "lower".
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.executescript("""
            CREATE TABLE query(term TEXT PRIMARY KEY, parent TEXT, depth INTEGER, state TEXT DEFAULT 'pending');
            CREATE TABLE edge(parent TEXT, child TEXT, discovered REAL, PRIMARY KEY(parent, child));
            CREATE TABLE decision(term TEXT NOT NULL, root TEXT NOT NULL, tier TEXT NOT NULL, rule TEXT NOT NULL,
              decided_at REAL NOT NULL, PRIMARY KEY(term, root));
            CREATE TABLE mark(term TEXT NOT NULL, root TEXT NOT NULL DEFAULT '', name TEXT NOT NULL, value REAL,
              label TEXT, detail TEXT, source TEXT, version TEXT, at REAL NOT NULL, PRIMARY KEY(term, root, name));
            CREATE TABLE batch(id INTEGER PRIMARY KEY, term TEXT, fetched REAL);
            CREATE TABLE series(batch_id INTEGER, date TEXT, value REAL, partial INTEGER, PRIMARY KEY(batch_id, date));
            CREATE TABLE related_response(id INTEGER PRIMARY KEY, parent TEXT);
            CREATE TABLE related_edge(response_id INTEGER, parent TEXT, child TEXT, kind TEXT, rank INTEGER,
              value REAL, formatted TEXT, PRIMARY KEY(response_id, kind, child));
            CREATE TABLE weight(term TEXT PRIMARY KEY, value REAL);
            INSERT INTO query VALUES ('seed', NULL, 0, 'done'), ('a', 'seed', 1, 'done'), ('b', 'seed', 1, 'done'),
              ('a1', 'a', 2, 'pending'), ('a2', 'a', 2, 'pending'), ('a11', 'a1', 3, 'failed');
            INSERT INTO edge VALUES ('seed', 'a', 0), ('seed', 'b', 0), ('a', 'a1', 0), ('a', 'a2', 0),
              ('a1', 'a11', 0), ('b', 'a1', 0);
            INSERT INTO decision VALUES ('seed', 'seed', 'main', 'depth', 1), ('a', 'seed', 'main', 'depth', 1),
              ('b', 'seed', 'lower', 'jev:no', 1), ('a1', 'seed', 'main', 'jev:yes', 1),
              ('a2', 'seed', 'main', 'embed>=0.8', 1), ('a2', 'other', 'lower', 'embed<0.5', 2),
              ('a11', 'seed', 'grey', 'awaiting_jev', 1);
            INSERT INTO mark (term, root, name, value, at) VALUES ('seed', 'seed', 'embed', 1, 1),
              ('a', 'seed', 'embed', 0.9, 1), ('b', 'seed', 'embed', 0.5, 1), ('a1', 'seed', 'embed', 0.8, 1),
              ('a2', 'seed', 'embed', 0.85, 1), ('a2', 'other', 'embed', 0.4, 2), ('a2', 'other', 'overlap', 0.1, 3);
            INSERT INTO batch VALUES (1, 'a', 0), (2, 'b', 0), (3, 'a1', 0);
            INSERT INTO related_response VALUES (1, 'a');
            INSERT INTO related_edge VALUES (1, 'a', 'a1', 'trends_top', 1, 100, '100'),
              (1, 'a', 'x', 'trends_rising', 1, 9000, 'Breakout');
            INSERT INTO weight VALUES ('a', 1.5);
        """)
        db.executemany("INSERT INTO series VALUES (?, date('2025-11-30', '+' || ? || ' days'), ?, ?)",
                       [(b, 7 * w, v, int(w == 53)) for w in range(54)
                        for b, v in ((1, 10 + w), (2, 60 - w), (3, 60 - w))])

        def rows(sql):
            return db.execute(sql.replace("${phrase:sqlstring}", "'a'")).fetchall()

        tree = rows(trends_branches.TABLE_SQL)
        self.assertEqual([r[0].replace(NBSP, " ") for r in tree],
                         ["seed", "└ a", "   └ a1", "      └ a11", "   └ a2", "└ b"])
        by_phrase = {r[0].strip(NBSP + "└ "): r for r in tree}
        self.assertEqual(by_phrase["a"][1:5], (1, 4 / 6, 3, 1))          # step, share of seed, grown, led here
        self.assertEqual(by_phrase["a1"][4], 2)                            # a and b lead to a1
        self.assertEqual([by_phrase[t][6] for t in ("a2", "a11", "b")], ["в стороне", "не оценены", "в стороне"])
        self.assertEqual(rows(trends_branches.STEPS_SQL)[1], ("1", 0.5, 0.5, 0.0))
        self.assertEqual(rows(trends_branches.DRIFT_SQL), [("a", 1, 1, 1)])
        self.assertEqual(rows(trends_branches.STATS_SQL), [(6, 2, 3, 6, 1, 0.6)])
        self.assertEqual(rows(trends_branches.CROSS_SQL), [("a1", 2)])
        self.assertEqual(rows(trends_finds.PATH_SQL), [(0, "seed"), (1, "a")])
        self.assertEqual(len(rows(trends_finds.CURVE_SQL)), 54)
        self.assertEqual(rows(trends_finds.FACTS_SQL)[0][0], "декабрь 2026")  # the best week of a: the last
        self.assertEqual(rows(trends_finds.PHRASE_SQL), [("a",)])               # measured, a clear curve, neighbours
        self.assertEqual({r[1] for r in rows(trends_finds.MORE_SQL)}, {"a1", "b"})
        self.assertEqual(rows(trends_finds.change_sql("DESC"))[0][1:3], ("a", "выше в 3,9 раза"))  # (58 + 1) / (14 + 1)
        cooling = rows(trends_finds.change_sql("ASC"))                        # b is off the topic: skipped
        self.assertEqual((cooling[0][1:3], {r[1] for r in cooling}), (("a1", "ниже в 4,4 раза"), {"a", "a1"}))
        peaks = rows(trends_finds.PEAKS_SQL)                                  # ноябрь 2025 … декабрь 2026
        self.assertEqual((len(peaks), peaks[0], peaks[2], peaks[-1]), (14, ("ноя 25", 2), ("янв 26", 0), ("дек", 1)))
        self.assertEqual(rows(trends_finds.BREAKOUTS_SQL), [("x", "a", 1)])
        self.assertEqual(rows(trends_finds.ODD_SQL), [("a2", "a", 0.4), ("b", "seed", 0.5)])  # latest decisions
        for sql in (trends_finds.RELATED_SQL, trends_finds.WORDS_SQL, trends_finds.TOP_SQL):
            self.assertTrue(rows(sql))

    def test_daily_pick_is_stable_within_a_day(self):
        # The finds of the day: one order all day, another the next day.
        import sqlite3
        db = sqlite3.connect(":memory:")
        keys = "(WITH RECURSIVE k(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM k WHERE x < 40) SELECT x FROM k)"

        def order(day):
            sql = daily("x").replace(TREND_DAY, str(day))
            return [r[0] for r in db.execute(f"SELECT x FROM {keys} ORDER BY {sql}")]
        self.assertEqual(order(2461382), order(2461382))
        self.assertNotEqual(order(2461382)[:8], order(2461383)[:8])
        self.assertEqual(sorted(order(2461383)), list(range(1, 41)))

    def test_rowid_first_finds_the_first_new_row(self):
        # The binary search of the platform pages against a scan, on an in-memory table.
        import sqlite3
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE t (seen TEXT)")
        db.executemany("INSERT INTO t VALUES (?)", [(f"2026-12-07T{h:02d}:{m:02d}:00",) for h in range(3) for m in range(60)])
        for since in ("2026-12-07T00:00:00", "2026-12-07T01:30:00", "2026-12-07T02:59:00", "2026-12-07T03:00:00"):
            count = db.execute(f"SELECT {rowid_since('t', 'seen', repr(since))}").fetchone()[0]
            self.assertEqual(count, db.execute("SELECT count(*) FROM t WHERE seen >= ?", (since,)).fetchone()[0], since)
        db.execute("DELETE FROM t")
        self.assertEqual(db.execute(f"SELECT {rowid_since('t', 'seen', repr('2026'))}").fetchone()[0], 0)

    def test_server_local_viewer_and_no_notifications(self):
        ini = (ROOT / "grafana.ini").read_text(encoding="utf-8")
        # D-071: every address; the firewall rule lets in the local subnet only (scripts/README.md).
        self.assertRegex(ini, r"(?m)^http_addr = 0\.0\.0\.0$")
        self.assertRegex(ini, r"(?m)^org_role = Viewer$")
        self.assertRegex(ini, r"(?m)^plugin_admin_enabled = false$")
        self.assertIn(f"cfg:security.admin_password=$__file{{{manage.PASSWORD.as_posix()}}}", manage.command())
        self.assertNotRegex(ini, r"(?m)^admin_password")
        self.assertRegex(ini, r"(?m)^\[smtp\]\nenabled = false$")
        alerting = sorted(p.name for p in (ROOT / "provisioning/alerting").iterdir())
        self.assertEqual(alerting, ["rules.yaml"])
        rules = (ROOT / "provisioning/alerting/rules.yaml").read_text(encoding="utf-8")
        for word in ("contactPoints", "notification_settings", "receiver"):
            self.assertNotIn(word, rules)



class StateOutsideCodeTest(unittest.TestCase):
    """Issue #6, D-069: Grafana's state lives outside every copy of the code; the code names no copy."""

    def test_config_names_no_copy_of_the_code(self):
        # Settings only, comments aside: a drive path may point at the collectors' databases, nothing else.
        files = [ROOT / "grafana.ini", *sorted((ROOT / "provisioning").rglob("*.yaml"))]
        for path in files:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith("#") or not re.search(r"(?<![A-Za-z])[A-Za-z]:[/\\]", line):
                    continue
                self.assertEqual(path.name, "sqlite.yaml", line)
                self.assertRegex(line, r"^      path: D:/coding-agents/earnings/")
        provider = (ROOT / "provisioning/dashboards/monitors.yaml").read_text(encoding="utf-8")
        self.assertRegex(provider, r"(?m)^      path: dashboards$")
        self.assertNotRegex((ROOT / "grafana.ini").read_text(encoding="utf-8"), r"(?m)^\[paths\]$")

    def test_state_is_outside_the_code(self):
        self.assertEqual((manage.STATE.parent.name, manage.STATE.name), ("collection-observability.data", "grafana"))
        self.assertFalse(manage.STATE.resolve().is_relative_to(manage.PROJECT.resolve()))
        for path in (manage.RUNTIME, manage.PLUGINS, manage.RECORD, manage.PASSWORD, manage.PILOT_DOWNLOADS):
            self.assertTrue(path.is_relative_to(manage.STATE), path)

    def test_command_takes_state_from_outside_and_pages_from_this_copy(self):
        args = dict(a[4:].split("=", 1) for a in map(str, manage.command()) if a.startswith("cfg:"))
        state = manage.STATE.as_posix()
        self.assertEqual(args, {
            "paths.data": f"{state}/data", "paths.logs": f"{state}/logs", "paths.plugins": f"{state}/plugins",
            "paths.provisioning": f"{ROOT.as_posix()}/provisioning",
            "security.admin_password": f"$__file{{{state}/admin-password.txt}}",
            "dashboards.default_home_dashboard_path": f"{ROOT.as_posix()}/dashboards/now.json"})
        self.assertEqual(manage.command()[-7:-6], [ROOT / "grafana.ini"])

    def test_start_runs_grafana_in_this_folder(self):
        # The dashboards provider's path is relative: Grafana resolves it against its working folder.
        with mock.patch.object(manage, "record", return_value=None), \
                mock.patch.object(manage, "occupied", return_value=False), \
                mock.patch.object(manage, "home", return_value=ROOT), \
                mock.patch.object(manage, "PASSWORD", ROOT / "grafana.ini"), \
                mock.patch.object(Path, "exists", return_value=True), \
                mock.patch.object(manage.runner, "start_outside_job", side_effect=RuntimeError("stop here")) as create:
            with self.assertRaises(RuntimeError):
                manage.start()
        command, cwd = create.call_args.args
        self.assertEqual(cwd, ROOT)
        self.assertEqual(command[:2], [ROOT / "bin" / "grafana.exe", "server"])

    def test_grafana_recorded_in_the_old_place_is_still_found(self):
        # After a pull and before move_state.py: stop must reach the Grafana started from the old state.
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder) / "state"
            legacy.mkdir()
            (legacy / "process.json").write_text('{"pid": 1, "image": "g", "created": 2}', encoding="utf-8")
            with mock.patch.object(manage, "RECORD", Path(folder) / "new" / "process.json"),                     mock.patch.object(manage, "LEGACY_STATE", legacy):
                self.assertEqual(manage.record(), {"pid": 1, "image": "g", "created": 2})
                with mock.patch.object(manage, "occupied", return_value=False),                         mock.patch.object(manage, "home", return_value=Path(folder) / "new"),                         mock.patch.object(manage, "owned", return_value=False):
                    with self.assertRaisesRegex(SystemExit, "move_state.py --apply"):
                        manage.start()

    def test_writes_stay_in_the_state(self):
        with self.assertRaises(RuntimeError):
            manage.own(ROOT / "state" / "process.json")
        self.assertEqual(manage.own(manage.RECORD), manage.RECORD.resolve())

if __name__ == "__main__":
    unittest.main()
