"""Check the running Grafana through its HTTP API as the anonymous Viewer (D-032, D-033, D-034, D-038, D-040).

    python -X utf8 -B verify.py

For every panel query, annotation query and variable query of the dashboards Grafana has
loaded, the script substitutes template variables and $__from/$__to as the browser does,
sends the queries to /api/ds/query and requires an answer without errors and with rows.
Panels on the "-- Dashboard --" source reuse another panel's result and are checked
through that panel. The variable-driven raw panels are checked for every table of every
platform. Also checked: anonymous access is Viewer (can read, cannot save), Explore is
open to it, and the alert rules are loaded and evaluate without errors. Telemetry stack (D-038):
Logs and Metrics Drilldown are enabled with a valid Grafana Labs signature, their files are served,
the anonymous viewer gets the Grafana version they need, and the loki and prometheus sources return
records of telemetry-probe (or of a collector's parser-* service, once the probe is past retention). Home «Сейчас»
(D-040, D-051): its Tempo, Prometheus, Loki and SQLite panels answer with rows, the pages come with their
attributes, and one refresh of all its panels at once, as the browser sends them, is timed. Database pages
(D-045, D-047): one refresh of the panels on their first screen is timed against their interval: Grafana
cancels queries still running at each tick, so a refresh must fit it (D-060). A panel's range is its own
window, the list «Период» read as its default.
The report goes to acceptance.json in Grafana's state outside the code (manage.STATE, D-069); exit code 1 on
any failure.
"""
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from pathlib import Path

from boards import platforms
from boards.nav import PHONE_TABS, PLATFORM_PAGES, TABS
from boards.public import PAGES
import manage  # STATE: acceptance.json outside the code (D-069)

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8890"
PLATFORMS = tuple(p["id"] for p in platforms.PLATFORMS)
UIDS = tuple(tab.uid for tab in [*TABS, *PHONE_TABS, *PAGES])
PAUSED_PAGES = {page for uid in platforms.PAUSED for page in (*PLATFORM_PAGES[uid], f"public-{uid}")}
GONE = ("telemetry", "bus")  # removed with the event bus (D-042)
APPS = {"grafana-lokiexplore-app": "/a/grafana-lokiexplore-app/explore",
        "grafana-metricsdrilldown-app": "/a/grafana-metricsdrilldown-app/drilldown"}
PROBE = "telemetry-probe"  # the stack's probe service of D-036; once past retention a collector's parser-* is read
LOOKBACK = 14 * 86400_000  # two weeks back: a collector or the probe has written within them (Loki keeps 90 days)
RULES = 3  # on the databases; the 6 on the bus were removed (D-042)
COUNTED = ("Что", "Запись")  # value counts kept in the report for these fields


def call(method, path, body=None, timeout=60, retry=True):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(URL + path, data=data, method=method,
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {}
    except TimeoutError:
        # A query slower than the timeout fails its check; the run goes on to report the rest.
        return 0, {"message": f"timed out after {timeout} s"}
    except ConnectionResetError:
        # Seen once on Windows after a 403 answer; one retry, a second reset fails the check.
        if retry:
            return call(method, path, body, timeout, retry=False)
        return 0, {"message": "connection reset"}


def served(path):
    """HTTP status of a static path (plugin files are not JSON)."""
    try:
        with urllib.request.urlopen(URL + path, timeout=60) as response:
            response.read()
            return response.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError:
        return 0


def relative(expr, now_ms):
    """'now-12h' -> epoch ms."""
    if expr == "now":
        return now_ms
    unit = {"m": 60, "h": 3600, "d": 86400}[expr[-1]]
    return now_ms - int(expr[4:-1]) * unit * 1000


def window(board, panel, at):
    """Start of a panel's range: its own window, the list «Период» read as its default (D-060), or the page's."""
    period = next((v["current"]["value"] for v in board.get("templating", {}).get("list", []) if v["name"] == "period"), "")
    own = (panel.get("timeFrom") or "").replace("$period", period)
    return relative("now-" + own, at) if own else relative(board["time"]["from"], at)


def seconds(refresh):
    """'5s', '1m' -> seconds."""
    return int(refresh[:-1]) * {"s": 1, "m": 60}[refresh[-1]]


def substitute(sql, frm, to, values):
    sql = sql.replace("$__from", str(frm)).replace("$__to", str(to))
    for name, value in values.items():
        sql = sql.replace("${%s}" % name, value).replace("$%s" % name, value)
    return sql


def run(targets, frm, to, values, keep=None):
    """Send the targets as the browser does. Hidden targets feed an SQL expression and are not in the
    answer, so only visible ones are reported. `keep` collects the frames of a refId: {refId: []}."""
    queries = []
    for t in targets:
        q = dict(t)
        uid = q["datasource"]["uid"]
        q["datasource"] = {"type": q["datasource"]["type"], "uid": values.get("platform") if uid == "${platform}" else uid}
        for key in ("queryText", "rawQueryText"):
            if key in q:
                q[key] = substitute(q[key], frm, to, values)
        q.update({"intervalMs": 60000, "maxDataPoints": 1000})
        queries.append(q)
    started = time.monotonic()
    status, answer = call("POST", "/api/ds/query", {"from": str(frm), "to": str(to), "queries": queries}, timeout=120)
    elapsed = round(time.monotonic() - started, 3)
    out = {}
    for q in queries:
        if q.get("hide"):
            continue
        result = (answer.get("results") or {}).get(q["refId"], {})
        if keep is not None and q["refId"] in keep:
            keep[q["refId"]].extend(result.get("frames") or [])
        frames = result.get("frames") or []
        rows = sum(len(f["data"]["values"][0]) if f.get("data", {}).get("values") else 0 for f in frames)
        fields = [fld["name"] for f in frames for fld in f.get("schema", {}).get("fields", [])]
        counts = {}
        for f in frames:
            for i, fld in enumerate(f.get("schema", {}).get("fields", [])):
                if fld["name"] in COUNTED and f.get("data", {}).get("values"):
                    for v in f["data"]["values"][i]:
                        counts.setdefault(fld["name"], {}).setdefault(str(v), 0)
                        counts[fld["name"]][str(v)] += 1
        out[q["refId"]] = {"status": result.get("status", status), "error": result.get("error") or answer.get("message"),
                           "frames": len(frames), "rows": rows, "fields": fields[:12], "counts": counts}
    return status, elapsed, out


def variable_values(var, values, now, frm=None, field=0):
    """Values of a query variable over [frm, now] (default: the last hour); field 1 is __value."""
    frm = frm or now - 3600_000
    target = {"refId": "V", "datasource": var["datasource"], "queryText": var["query"], "rawQueryText": var["query"],
              "queryType": "table", "timeColumns": []}
    queries = [dict(target)]
    uid = target["datasource"]["uid"]
    queries[0]["datasource"] = {"type": target["datasource"]["type"],
                                "uid": values.get("platform") if uid == "${platform}" else uid}
    for key in ("queryText", "rawQueryText"):
        queries[0][key] = substitute(queries[0][key], frm, now, values)
    status, answer = call("POST", "/api/ds/query", {"from": str(frm), "to": str(now), "queries": queries})
    frames = (answer.get("results") or {}).get("V", {}).get("frames") or []
    if status != 200 or not frames or len(frames[0]["data"]["values"]) <= field:
        return []
    return [str(v) for v in frames[0]["data"]["values"][field]]


def frame_rows(frames):
    """Rows of the first frame as dicts."""
    if not frames or not frames[0].get("data", {}).get("values"):
        return []
    names = [f["name"] for f in frames[0]["schema"]["fields"]]
    return [dict(zip(names, row)) for row in zip(*frames[0]["data"]["values"])]


def ok(entry, paused=False):
    """No query fails and the panel shows rows: a panel of several queries may have some empty (a pause of
    the collector that did not happen). A paused platform (D-075) sends nothing: its panels may be empty."""
    results = entry["results"].values()
    return all(r["status"] == 200 and not r["error"] for r in results) and (
        paused or any(r["rows"] > 0 for r in results))


def main():
    report = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "url": URL, "checks": [], "panels": []}
    failures = []

    def check(name, passed, detail=None):
        report["checks"].append({"check": name, "ok": bool(passed), "detail": detail})
        if not passed:
            failures.append(name)

    status, health = call("GET", "/api/health")
    check("health", status == 200 and health.get("database") == "ok", health)
    status, user = call("GET", "/api/access-control/user/permissions")
    check("anonymous can open Explore (viewers_can_edit)", status == 200 and "datasources:explore" in user,
          {"status": status, "explore": "datasources:explore" in (user or {})})
    status, saved = call("POST", "/api/dashboards/db", {"dashboard": {"title": "probe"}, "overwrite": False})
    check("anonymous cannot save dashboards", status in (401, 403), {"status": status})
    status, _ = call("POST", "/api/datasources", {"name": "probe", "type": "frser-sqlite-datasource", "access": "proxy"})
    check("anonymous cannot create datasources", status in (401, 403), {"status": status})
    status, search = call("GET", "/api/search?type=dash-db")
    check("dashboards loaded, the bus ones gone", status == 200 and set(UIDS) <= {d["uid"] for d in search}
          and not set(GONE) & {d["uid"] for d in search}, [d["title"] for d in search] if status == 200 else status)
    status, sources = call("GET", "/api/datasources")
    check("bus datasource gone", status in (200, 403) and not any(
        s.get("uid") == "bus" for s in (sources if isinstance(sources, list) else [])), {"status": status})
    status, home = call("GET", "/api/dashboards/home")
    # home_page in grafana.ini comes before the file home page (default_home_dashboard_path): «Сейчас» in kiosk.
    check("home page is Сейчас in kiosk mode", status == 200 and home.get("redirectUri") == "/d/now?kiosk",
          home.get("redirectUri") if status == 200 else status)

    # Telemetry stack (D-038): the Drilldown apps compare the Grafana version as semver and fail to
    # load when it is hidden from the anonymous viewer.
    status, settings = call("GET", "/api/frontend/settings")
    check("anonymous viewer gets the Grafana version (Drilldown needs it)",
          status == 200 and bool(settings.get("buildInfo", {}).get("version")), settings.get("buildInfo", {}).get("version"))
    stack = {}
    for app, page in APPS.items():
        status, plugin = call("GET", f"/api/plugins/{app}/settings")
        detail = {k: plugin.get(k) for k in ("enabled", "signature", "signatureType", "signatureOrg")}
        detail.update(version=plugin.get("info", {}).get("version"), module=served(f"/public/plugins/{app}/module.js"),
                      page=page)
        stack[app] = detail
        check(f"{app}: enabled, Grafana Labs signature valid, files served",
              status == 200 and detail["enabled"] and detail["signature"] == "valid"
              and detail["signatureOrg"] == "Grafana Labs" and detail["module"] == 200, detail)
    now = int(time.time() * 1000)
    status, services = call("GET", "/api/datasources/uid/loki/resources/label/service_name/values")
    services = services.get("data") or [] if status == 200 else []
    # A collector sends logs, traces and metrics; another probe may send logs only (otel-logprobe).
    service = next((s for s in [PROBE] + sorted(s for s in services if s.startswith("parser-")) if s in services),
                   services[0] if services else PROBE)
    status, answer = call("POST", "/api/ds/query", {"from": str(now - LOOKBACK), "to": str(now), "queries": [
        {"refId": "L", "datasource": {"type": "loki", "uid": "loki"}, "expr": f'{{service_name="{service}"}}',
         "queryType": "range", "maxLines": 100}]})
    frames = (answer.get("results") or {}).get("L", {}).get("frames") or []
    lines = sum(len(f["data"]["values"][0]) for f in frames if f.get("data", {}).get("values"))
    stack["loki"] = {"services": services, "service": service, "lines": lines}
    check(f"loki: records of {service}", status == 200 and lines > 0, stack["loki"])
    status, answer = call("POST", "/api/ds/query", {"from": str(now - LOOKBACK), "to": str(now), "queries": [
        {"refId": "P", "datasource": {"type": "prometheus", "uid": "prometheus"}, "instant": True, "range": False,
         "expr": f'count by (__name__) (last_over_time({{job="coding-agents/{service}"}}[14d]))'}]})
    frames = (answer.get("results") or {}).get("P", {}).get("frames") or []
    names = sorted(fld.get("labels", {}).get("__name__", "") for f in frames for fld in f["schema"]["fields"][1:])
    stack["prometheus"] = {"job": f"coding-agents/{service}", "metrics": names}
    check(f"prometheus: metrics of {service}", status == 200 and bool(names), stack["prometheus"])
    report["telemetry_stack"] = stack

    boards = {}
    for uid in UIDS:
        status, body = call("GET", f"/api/dashboards/uid/{uid}")
        if status != 200:
            check(f"dashboard {uid}", False, status)
            continue
        boards[uid] = body["dashboard"]

    def first(values):
        return values[0] if values else ""

    def table_values(variables, values, table):
        values = dict(values, table=table)
        values["tcol"] = first(variable_values(variables["tcol"], values, now))
        values["cols:raw"] = first(variable_values(variables["cols"], values, now))
        values["what:raw"] = first(variable_values(variables["what"], values, now))
        values["wnd:raw"] = first(variable_values(variables["wnd"], values, now))
        return values

    base_values = {"platform": "upwork"}
    for uid, board in boards.items():
        frm, to = relative(board["time"]["from"], now), now
        variables = {v["name"]: v for v in board.get("templating", {}).get("list", [])}
        values = dict(base_values)
        if "period" in variables:  # the annotations read the chosen period (D-060)
            values["period"] = variables["period"]["current"]["value"]
        if "table" in variables:
            values = table_values(variables, values, variables["table"]["current"]["value"])
        if "phrase" in variables:  # Находки Trends: the phrase of the day, quoted as ${phrase:sqlstring} does
            phrase = first(variable_values(variables["phrase"], values, now))
            check(f"{uid}: phrase of the day picked", bool(phrase), phrase)
            values["phrase:sqlstring"] = "'" + phrase.replace("'", "''") + "'"
        for p in [q for top in board["panels"] for q in [top] + top.get("panels", [])]:
            if p["type"] == "row":
                continue
            entry = {"dashboard": uid, "id": p["id"], "title": p["title"], "type": p["type"]}
            targets = [t for t in p.get("targets", []) if "queryText" in t or "expr" in t or "query" in t]
            if p["type"] == "alertlist":
                entry["checked_by"] = "alert rules below"
            elif p["type"] == "text":
                entry["checked_by"] = "text, no query"
            elif not targets and any(t.get("datasource", {}).get("uid") == "-- Dashboard --" for t in p.get("targets", [])):
                source = p["targets"][0]["panelId"]
                entry["checked_by"] = f"reuses panel {source} (-- Dashboard -- source)"
                entry["source_ok"] = any(e.get("id") == source and e["dashboard"] == uid and e.get("ok")
                                         for e in report["panels"])
                if not entry["source_ok"]:
                    failures.append(f"{uid}/{p['title']}")
            else:
                status, elapsed, results = run(targets, window(board, p, now), to, values)
                entry.update({"http": status, "seconds": elapsed, "results": results})
                entry["ok"] = status == 200 and ok(entry, uid in PAUSED_PAGES)
                if not entry["ok"]:
                    failures.append(f"{uid}/{p['title']}")
            report["panels"].append(entry)
        for a in board.get("annotations", {}).get("list", []):
            if "target" not in a:
                continue
            status, elapsed, results = run([a["target"]], frm, to, values)
            entry = {"dashboard": uid, "annotation": a["name"], "http": status, "seconds": elapsed, "results": results}
            # An annotation may legitimately be empty (no restart or pause in the range); errors are not.
            entry["ok"] = status == 200 and all(r["status"] == 200 and not r["error"] for r in results.values())
            entry["events"] = sum(r["rows"] for r in results.values())
            report["panels"].append(entry)
            if not entry["ok"]:
                failures.append(f"{uid}/annotation {a['name']}")

    # Сейчас (D-040, D-051): pages from Tempo with their attributes, feeds with their columns, and the cost
    # of one refresh. Counts and the log are checked by the panel loop above.
    board = boards.get("now")
    if board:
        panels = [p for p in board["panels"] if p.get("targets")]
        refresh = seconds(board["refresh"])
        for p in panels:
            _, _, results = run(p["targets"], window(board, p, now), now, base_values)
            fields = results["A"]["fields"]
            if p["title"].endswith(": страницы сейчас"):
                check(f"Сейчас: {p['title']} — {results['A']['rows']} pages with their attributes",
                      results["A"]["rows"] > 0
                      and {"parser.task.kind", "parser.outcome", "url.full", "traceIdHidden"} <= set(fields),
                      {"fields": fields, "outcomes": results["A"]["counts"].get("parser.outcome")})
            elif p["title"].endswith(": что пишется в базу"):
                check(f"Сейчас: {p['title']} — {results['A']['rows']} rows with their columns",
                      results["A"]["rows"] > 0 and {"time", "Что", "Запись", "Название", "url"} <= set(fields),
                      {"fields": fields, "what": results["A"]["counts"]})
        rounds, slowest = [], {}
        for _ in range(3):
            at = int(time.time() * 1000)
            started = time.monotonic()
            with ThreadPoolExecutor(len(panels)) as pool:
                answers = list(pool.map(lambda p: run(p["targets"], window(board, p, at), at, base_values), panels))
            rounds.append(round(time.monotonic() - started, 2))
            for p, (_, spent, _) in zip(panels, answers):
                slowest[p["title"]] = max(slowest.get(p["title"], 0), spent)
        report["now_refresh"] = {"rounds": rounds, "slowest_panels": dict(sorted(slowest.items(), key=lambda i: -i[1])[:4])}
        # Grafana cancels the queries still running at each tick (D-060): a slower refresh leaves panels empty.
        check(f"Сейчас: one refresh of all {len(panels)} panels within its {refresh} s interval",
              max(rounds) < refresh, report["now_refresh"])

    # База Trends (D-045): one refresh of the panels in view (the dictionary row is collapsed) well under
    # its 10 s interval; the platform database pages (D-047): their first screen, scheme, feed and fresh
    # items (Grafana loads the panels below it when scrolled to).
    # The phone pages (D-072): all their panels, as a phone scrolls through them within one interval.
    timed = ("trends-db", "fiverr-db", "upwork-db", "fh-db", *(tab.uid for tab in PHONE_TABS))
    for uid in timed:
        board = boards.get(uid)
        if not board:
            continue
        first_row = min((p["gridPos"]["y"] for p in board["panels"] if p["type"] == "row"), default=None)
        panels = [p for p in board["panels"] if p.get("targets")
                  and (uid == "trends-db" or first_row is None or p["gridPos"]["y"] <= first_row + 1)]
        refresh = seconds(board["refresh"])
        rounds, slowest = [], {}
        for _ in range(3):
            at = int(time.time() * 1000)
            started = time.monotonic()
            with ThreadPoolExecutor(len(panels)) as pool:
                answers = list(pool.map(lambda p: run(p["targets"], window(board, p, at), at, base_values), panels))
            rounds.append(round(time.monotonic() - started, 2))
            for p, (_, spent, _) in zip(panels, answers):
                slowest[p["title"]] = max(slowest.get(p["title"], 0), spent)
        report[f"{uid}_refresh"] = {"rounds": rounds, "slowest_panels": dict(sorted(slowest.items(), key=lambda i: -i[1])[:4])}
        check(f"{board['title']}: one refresh of all {len(panels)} panels in view within its {refresh} s interval",
              statistics.median(rounds) < refresh, report[f"{uid}_refresh"])

    # Базы: both panels for every table of every platform.
    board = boards.get("databases")
    if board:
        variables = {v["name"]: v for v in board["templating"]["list"]}
        panels = [p for p in board["panels"] if p["type"] != "row"]
        sweep = []
        for platform in PLATFORMS:
            for table in variable_values(variables["table"], dict(base_values, platform=platform), now):
                values = table_values(variables, dict(base_values, platform=platform), table)
                for p in panels:
                    status, elapsed, results = run(p["targets"], window(board, p, now), now, values)
                    errors = [r["error"] for r in results.values() if r["status"] != 200 or r["error"]]
                    sweep.append({"platform": platform, "table": table, "tcol": values["tcol"], "panel": p["title"],
                                  "seconds": elapsed, "rows": sum(r["rows"] for r in results.values()),
                                  "what": results["A"]["counts"].get("Что"),
                                  "ok": status == 200 and not errors, "error": errors[:1]})
        report["variable_sweep"] = sweep
        bad = [s for s in sweep if not s["ok"]]
        check("Базы: both panels work for every table of every platform", sweep and not bad,
              {"queries": len(sweep), "failed": bad[:5],
               "tables": {pl: len({s["table"] for s in sweep if s["platform"] == pl}) for pl in PLATFORMS}})
        changed = [s for s in sweep if s["what"] and s["what"].get("изменена")]
        # The databases started empty on 07.12.2026 (D-050): a record gets its second version only
        # when it is read again (Upwork jobs within 15 min, FH projects in 6 h, Fiverr in 7 days).
        check("Базы: version tables show changed records", len(changed) >= 1,
              [(s["platform"], s["table"], s["what"]) for s in changed][:8])

    # Сбор: the verdict answers for the three platforms and Google Trends (D-075). Their verdicts matched the summary on :8883
    # for all three platforms on 07.12.2026 (D-034); :8883 was removed in D-037.
    board = boards.get("collection")
    if board:
        panels = {p["title"]: p for p in board["panels"]}
        at = int(time.time() * 1000)
        frm = window(board, panels["Сбор по базам площадок"], at)
        keep = {t["refId"]: [] for t in panels["Сбор по базам площадок"]["targets"]}
        status, elapsed, _ = run(panels["Сбор по базам площадок"]["targets"], frm, at, base_values, keep)
        ours = {row["Площадка"]: row for frames in keep.values() for row in frame_rows(frames)}
        check("Сбор: the verdict has the three platforms and Google Trends", status == 200 and len(ours) == 4,
              {"seconds": elapsed, "verdict": list(ours.values())})
        report["collection"] = [{"platform": name, "verdict": row.get("Сбор"), "reason": row.get("Причина")}
                                for name, row in ours.items()]

    status, rules = call("GET", "/api/prometheus/grafana/api/v1/rules")
    loaded = [r for g in (rules.get("data", {}).get("groups") or []) for r in g.get("rules", [])] if status == 200 else []
    report["alert_rules"] = [{"name": r["name"], "state": r.get("state"), "health": r.get("health"),
                              "lastError": r.get("lastError"),
                              "instances": [{"platform": a.get("labels", {}).get("platform"), "state": a.get("state"),
                                             "value": a.get("value")} for a in r.get("alerts", [])]} for r in loaded]
    check("alert rules loaded and evaluated without errors",
          len(loaded) == RULES and all(r.get("health") == "ok" for r in loaded), report["alert_rules"])

    report["ok"] = not failures
    report["failures"] = failures
    manage.STATE.mkdir(parents=True, exist_ok=True)
    (manage.STATE / "acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for e in report["panels"]:
        name = e.get("title") or ("аннотация: " + e["annotation"] if "annotation" in e else f"{e['type']} без заголовка")
        rows = sum(r["rows"] for r in e.get("results", {}).values()) if "results" in e else "—"
        mark = "ok " if e.get("ok", e.get("source_ok", True)) else "ERR"
        print(f"{mark} {e['dashboard']:7s} {str(e.get('seconds', '')):>6s} rows={rows!s:>6s}  {name}  "
              f"{e.get('checked_by', '')}")
    for r in report.get("collection", []):
        print(f"    Сбор {r['platform']}: {r['verdict']} «{r['reason']}»")
    if "now_refresh" in report:
        print(f"    Сейчас, одно обновление всех панелей: {report['now_refresh']}")
    for uid in timed:
        if f"{uid}_refresh" in report:
            print(f"    {uid}, одно обновление первого экрана: {report[uid + '_refresh']}")
    for name, detail in report["telemetry_stack"].items():
        print(f"    стек {name}: {json.dumps(detail, ensure_ascii=False)[:200]}")
    for c in report["checks"]:
        print(("ok " if c["ok"] else "ERR") + " " + c["check"])
    print("ALL OK" if report["ok"] else "FAILED: " + "; ".join(failures))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
