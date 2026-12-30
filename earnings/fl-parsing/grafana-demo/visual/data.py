"""Invented data for the visual checks: databases of the collectors' real schemas (schema/*.sql, invent.py) and a
stand-in for Prometheus, Loki and Tempo. Nothing here comes from the collected sites: names and numbers are made up,
long on purpose, to try the narrow columns."""

import json
import math
import random
import re
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from invent import Inventor, iso, spread

N = 1200  # records of the main tables: a page every 4 minutes, a little over three days with a break of 3 hours
KINDS = {  # the kinds of page of a collector, as its queue and spans name them (boards/otel.py)
    "upwork": ("job", "head", "search"),
    "freelancehunt": ("project", "feed", "employer", "freelancer", "reviews", "work", "media"),
    "fiverr": ("gig", "listing", "directory", "seller", "reviews", "portfolio", "category", "media")}
ERRORS = ("503", "request_failed:ConnectionError", "attempts_exhausted", "ParseError")


def clock(now, last):
    """Times of rows that end `last` seconds ago, one in 4 minutes, with a break of 3 hours in the middle."""
    def at(i, n):
        back = n - i
        return now - last - 240 * back - (3 * 3600 if back > n * 0.6 else 0)
    return at


def queue(platform, at, now):
    """The columns of a collector's queue: most pages read, some waiting, given up or gone."""
    kinds = KINDS[platform]

    def status(i):
        return {0: "pending", 1: "failed", 2: "gone"}.get(i % 40, "pending" if i % 9 == 0 else "done")
    return {"url": lambda i: f"https://example.com/{kinds[i % len(kinds)]}/a-page-with-a-long-address-{i}",
            "kind": lambda i: kinds[i % len(kinds)], "status": status,
            "attempts": lambda i: {0: 2, 1: 5, 2: 1}.get(i % 40, 0 if status(i) == "pending" else 1),
            # A failed page failed at its row's time: ready_at is that and the pause before the next attempt.
            "ready_at": lambda i: at(i, N) + {0: 300, 1: 86400, 2: 60}[i % 40] if i % 40 < 3 else (
                now + 60 * spread(i, -300, 3000)),
            "error": lambda i: ERRORS[i % len(ERRORS)] if i % 40 < 3 else None,
            "done_at": lambda i: iso(at(i, N)) if status(i) == "done" else None}


def files():
    """Files of three places: on the PC (no row in file_place), waiting for the upload, on Google Drive."""
    def digest(i):
        return f"{i:064x}"
    return ({"sha256": digest, "bytes": lambda i: 1000 * spread(i, 30, 90000)},
            {"sha256": digest, "path": lambda i: f"seller_{i}/gigs/logo-design-{i}/01-cover.jpg",
             "remote": "gdrive:media", "location": lambda i: "cloud" if i % 4 else "outbox",
             "bytes": lambda i: 1000 * spread(i, 30, 90000)})


def platform(folder, name, now, last, tables, columns=None):
    at = clock(now, last)
    file, place = files()
    rows = {**dict.fromkeys(tables, N), "queue": N, "files": 300, "file_place": 200}
    db = Inventor(name, at, rows, {"queue": queue(name, at, now), "files": file, "file_place": place,
                                   **(columns or {})}).write(folder / f"{name}.sqlite")
    db.execute("PRAGMA user_version = 8")
    db.close()


def databases(folder, now=None):
    """The four databases. Upwork and Trends write now, Freelancehunt stands for 3 hours, Fiverr wrote 7 minutes
    ago: «Идёт ли сбор» shows each colour."""
    now = now or time.time()
    folder = Path(folder)

    def fixed(i):
        return i % 2 == 0
    job = {"contract_type": lambda i: "fixed" if fixed(i) else "hourly",
           "budget_cents": lambda i: 1000000 if i % 8 == 0 else 100 * spread(i, 5, 2900) if fixed(i) else None,
           "hourly_min_cents": lambda i: None if fixed(i) else 12500,
           "hourly_max_cents": lambda i: None if fixed(i) else 15000}
    platform(folder, "upwork", now, 40, ("job", "job_version", "job_card", "job_brief"), {
        "job_version": {**job, "url": lambda i: f"https://example.com/jobs/{i}"}, "job_card": job})

    platform(folder, "freelancehunt", now, 3 * 3600,
             ("project", "project_version", "bid", "bid_version", "project_page", "project_page_version", "freelancer",
              "freelancer_version", "employer", "employer_version", "work", "work_version", "review", "review_version"),
             {"project_version": {"budget_cents": lambda i: None if i % 3 == 0 else 15000000},
              "bid_version": {"project_id": lambda i: N - (i * i + i) % 97, "freelancer_login": lambda i: (
                  "studio_with_a_very_long_login" if i % 7 == 0 else f"freelancer_{(i * i) % 60}")}})

    paths = ("/categories/graphics-design/creative-logo-design", "/categories/programming-tech/ai-coding",
             "/categories/video-animation/video-editing")
    # A gig every 5 hours: «Новые гиги» shows the clock of today's gigs and the date of older ones.
    gigs = 300
    platform(folder, "fiverr", now, 7 * 60,
             ("listing_page", "listing_page_version", "seller", "seller_version", "review", "review_version",
              "portfolio_project", "portfolio_project_version"),
             {"gig_version": {"title": lambda i: "I will " + ("design a minimalist logo with source files and unlimited "
                                                              "revisions" if i % 3 else "edit your video"),
                              "observed_at": lambda i: iso(now - 7 * 60 - 5 * 3600 * (gigs - i)),
                              "min_price_cents": lambda i: 500 * (i % 9 + 1)},
              "listing_page_version": {"path": lambda i: paths[i % len(paths)],
                                       "filters": lambda i: "filter=new" if i % 2 else "ref=price:0,50"},
              "listing_page_gig": {"gig_id": lambda i: gigs - i % 60}},
             )
    trends(folder, now)


# The map of phrases: every phrase is a word added to its parent.
SEEDS = ("vpn", "website builder")
ADDED = ("for streaming", "free", "best", "for small business", "how to", "reddit", "alternatives without a monthly "
         "subscription", "2027", "for iphone", "near me", "cheap")
TERMS = 600


def trends(folder, now):
    """google-trends' database: a tree of phrases, a year of weeks for each measured one, their weights and
    neighbours. The collector works, its gateway is on a pause."""
    terms, parents, depths = list(SEEDS), [None] * len(SEEDS), [0] * len(SEEDS)
    while len(terms) < TERMS:
        i = len(terms)
        parent = spread(i, 0, min(i - 1, 8 + i // 2))
        word = ADDED[i % len(ADDED)]
        terms.append(f"{terms[parent]} {word}" if len(terms[parent]) < 60 else f"{SEEDS[i % 2]} {word} {i}")
        parents.append(terms[parent])
        depths.append(depths[parent] + 1)
    terms = [t if terms.index(t) == i else f"{t} {i}" for i, t in enumerate(terms)]
    at = clock(now, 70)
    measured = [i for i in range(TERMS) if i % 3 != 1]
    db = Inventor("trends", at, dict.fromkeys(
        ("query", "batch", "series", "edge", "weight", "related_response", "related_edge", "decision", "mark",
         "branch_root", "setting", "route_pause", "claim", "worker"), 0), {}).write(folder / "trends.sqlite")

    def fill(table, columns, rows):
        db.executemany(f"INSERT OR IGNORE INTO {table}({columns}) VALUES ({', '.join('?' * (columns.count(',') + 1))})",
                       rows)

    fill("query", "term, parent, depth, state, attempts, added", [
        (t, parents[i], depths[i], "done" if i % 3 != 1 else "failed" if i % 15 == 1 else "pending", 1, at(i + 1, TERMS))
        for i, t in enumerate(terms)])
    edges = [(parents[i], t, at(i + 1, TERMS)) for i, t in enumerate(terms) if parents[i]]
    edges += [(terms[spread(i, 0, 200)], terms[i % 40 + 2], at(i + 1, TERMS)) for i in range(TERMS)]
    fill("edge", "parent, child, discovered", edges)
    exits = ("tor-1", "psiphon-de", "warp-1", "hide-me-2", "opera-3")
    batches = [(k + 1, terms[i], exits[k // 9 % len(exits)], at(k + 1, len(measured)), 53) for k, i in enumerate(measured)]
    fill("batch", "id, term, provider, fetched, rows", batches)
    monday = date.fromtimestamp(now) - timedelta(days=date.fromtimestamp(now).weekday())

    def interest(k, week):
        season = 1 + math.sin(week / 53 * 2 * math.pi + k)
        return max(0, min(100, round(15 + 25 * season + (k % 5 - 2) * week / 4 + spread(k + week, 0, 14))))
    fill("series", "batch_id, date, value, partial", [
        (k + 1, (monday - timedelta(weeks=52 - week)).isoformat(), interest(k, week), int(week == 52))
        for k in range(len(measured)) for week in range(53)])
    fill("weight", "term, value, low, high, anchor, measured, status", [
        (terms[i], 40 / (k + 1), 0.1, 50, "vpn", at(k + 1, len(measured)), "ok") for k, i in enumerate(measured)])
    fill("related_response", "id, parent, provider, fetched", [
        (k + 1, terms[i], exits[k % len(exits)], at(k + 1, len(measured))) for k, i in enumerate(measured)])
    fill("related_edge", "response_id, parent, child, kind, rank, value, formatted", [
        (k + 1, terms[i], f"{ADDED[(k + rank) % len(ADDED)]} {terms[(k * 7 + rank) % 90]}", kind, rank, 100 - 9 * rank,
         ("Breakout" if rank < 3 else f"+{900 - rank * 70}%") if kind == "trends_rising" else str(100 - 9 * rank))
        for k, i in enumerate(measured) for kind in ("trends_top", "trends_rising") for rank in range(8)])
    fill("decision", "term, root, tier, rule, decided_at", [
        (t, "vpn", ("main", "main", "lower", "grey")[i % 4], "cascade", at(i + 1, TERMS)) for i, t in enumerate(terms)])
    fill("mark", "term, root, name, value, at", [
        (t, "vpn", "embed", spread(i, 20, 99) / 100, at(i + 1, TERMS)) for i, t in enumerate(terms)])
    fill("branch_root", "term", [(t,) for t in SEEDS])
    fill("route_pause", "key, until", [("gateway", now + 1500)])
    fill("setting", "key, value", [("gateway_pause_reason", "gateway unavailable")])
    db.commit()
    db.close()


# What the labels of a PromQL answer hold. The stand-in reads the labels an expression groups by, not its metric.
OUTCOMES = ("done", "unchanged", "retry", "postponed", "failed", "unavailable")
STAGES = ("wait queue", "take task", "wait gateway", "fetch page", "parse page", "save records", "collect page",
          "fetch file", "save file", "collect file")
LABELS = {"parser_outcome": OUTCOMES, "span_name": STAGES, "error_type": ERRORS[:3],
          "gateway_site": ("upwork", "trends", "freelancehunt", "freelancehunt-api", "fiverr"),
          "gateway_route_provider": ("opera", "psiphon", "tor", "proton", "hide_me", "warp"),
          "gateway_solver": ("capsolver", "captcha_ai", "the_impulse"), "gateway_outcome": ("done", "failed")}
SOLVE_ERRORS = ("external_bridge_unavailable", "ERROR_CAPTCHA_UNSOLVABLE", "timeout")
LOG = ("collector started", "gateway unavailable, waiting 300 s: http://127.0.0.1:18890/v1/fetch refused the connection",
       "page given up after 5 attempts: https://example.com/a/very/long/path/without/any/space/in/it/at/all/12345678")


def platform_of(text):
    return next((name for name in KINDS if name in text), "upwork")


def labels_of(expr):
    """The label sets of the answer: every value of the labels of the widest `by (...)`, then the label_replace calls
    of the expression, then only the labels its outer `by` keeps."""
    groups = [[label.strip().strip('"') for label in by.split(",")] for by in re.findall(r"by \(([^)]*)\)", expr)]
    replaces = re.findall(r'"([^"]*)", "([^"]*)", "([^"]*)", "([^"]*)"\)', expr)
    made = {target for target, *_ in replaces}
    sets = [{}]
    for label in dict.fromkeys(label for group in groups for label in group if label != "le"):
        if label not in made or label in LABELS:
            values = (KINDS[platform_of(expr)] if label == "parser_task_kind" else
                      SOLVE_ERRORS if label == "error_type" and "gateway_" in expr else LABELS.get(label, ("a",)))
            sets = [{**one, label: value} for one in sets for value in values]
    for label, values in re.findall(r'(\w+)=~"([^"]*)"', expr):
        sets = [one for one in sets if label not in one or re.fullmatch(values, one[label])]
    if made and "parser_task_kind" in {source for _, _, source, _ in replaces} and "parser_task_kind" not in sets[0]:
        sets = [{**one, "parser_task_kind": kind} for one in sets for kind in KINDS[platform_of(expr)]]
    for target, template, source, pattern in replaces:
        for one in sets:
            found = re.fullmatch(pattern.replace("\\\\", "\\"), one.get(source, ""))
            if found:
                one[target] = found.expand(re.sub(r"\$(\d)", r"\\\1", template))
    if groups and groups[0] and re.match(r"(sum|max) by", expr):
        sets = [{k: v for k, v in one.items() if k in groups[0]} for one in sets]
    return sets[:12]


def scale(expr):
    """The range of a value by what the expression measures."""
    if "histogram_quantile" in expr:
        return 0.05, 48
    if re.search(r"\) / sum", expr):
        return 0, 0.09
    if "latency_sum" in expr or "rate(" in expr:
        return 0.05, 13
    if "cost" in expr:
        return 1, 9
    return 3, 1300


def prometheus(path, form):
    expr = form.get("query", [""])[0]
    sets, (low, high) = labels_of(expr), scale(expr)
    seeded = random.Random(expr)
    whole = high > 100
    base = [seeded.randint(low, high) if whole else round(seeded.uniform(low, high), 3) for _ in sets]
    if "query_range" not in path:
        at = float(form.get("time", [time.time()])[0])  # the time asked for: a table merges its queries by it
        return {"resultType": "vector", "result": [{"metric": m, "value": [at, str(b)]} for m, b in zip(sets, base)]}
    start, end, step = (float(form[key][0]) for key in ("start", "end", "step"))
    points = [start + step * i for i in range(int((end - start) / step) + 1)]
    return {"resultType": "matrix", "result": [
        {"metric": m, "values": [[t, str(round(b / (100 if whole else 1) * seeded.uniform(0.5, 1.5), 2))] for t in points]}
        for m, b in zip(sets, base)]}


VISITS = ("203.0.113.7 · Всё · Android", "2001:db8:85a3:8d3:1319:8a2e:370:7348 · Freelancehunt · iPhone",
          "198.51.100.23 · /wp-login.php · Mozilla/5.0 (compatible; a robot of the internet; +http://example.com)")


def loki(query, start=0, end=0):
    if 'service_name="door"' in query:
        now = time.time_ns()
        if "count" in query:
            return {"resultType": "vector", "result": [{"metric": {}, "value": [now / 10**9, "12"]}]}
        values = [[str(now - i * 7000 * 10**9), VISITS[2] if 'page = ""' in query else VISITS[i % 2]] for i in range(20)]
        values = [v for v in values if start <= int(v[0]) < (end or now + 1)]  # Grafana asks in parts
        return {"resultType": "streams", "result": [{"stream": {"service_name": "door"}, "values": values}]}
    now = time.time_ns()
    values = [[str(now - i * 1800 * 10**9), mark + LOG[i % len(LOG)]]
              for i, mark in enumerate(("", "⚠ ", "✖ ", "", "⚠ ", "✖ "))]
    return {"resultType": "streams", "result": [{"stream": {"service_name": "parser"}, "values": values}]}


def tempo(query, limit):
    """The newest «collect page» spans with the attributes the query selects; failures only when it asks for them."""
    kinds, now = KINDS[platform_of(query)], time.time_ns()
    outcomes = ("retry", "failed") if "error" in query else OUTCOMES
    values = {"parser.task.kind": lambda i: kinds[i % len(kinds)], "parser.outcome": lambda i: outcomes[i % len(outcomes)],
              "error.type": lambda i: ERRORS[i % len(ERRORS)],
              "url.full": lambda i: f"https://example.com/{kinds[i % len(kinds)]}/a-page-with-a-long-address-{i}"}
    selected = re.findall(r"span\.([\w.]+)", query.partition("select(")[2])
    traces = []
    for i in range(min(limit, 30)):
        start = str(now - (i * 9 + 5) * 10**9)
        attributes = [{"key": key, "value": {"stringValue": values[key](i)}} for key in selected]
        span = {"spanID": f"{i + 1:016x}", "name": "collect page", "startTimeUnixNano": start,
                "durationNanos": str(spread(i, 200, 48000) * 10**6), "attributes": attributes}
        traces.append({"traceID": f"{i + 1:032x}", "rootServiceName": "parser", "rootTraceName": "collect page",
                       "startTimeUnixNano": start, "durationMs": 900, "spanSets": [{"spans": [span], "matched": 1}]})
    return {"traces": traces, "metrics": {}}


class Handler(BaseHTTPRequestHandler):
    """The few answers Grafana's Prometheus, Loki and Tempo sources need for the pages."""

    def do_GET(self):
        url = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        form = {**parse_qs(url.query), **parse_qs(body)}
        if url.path == "/api/search":
            answer = tempo(form.get("q", [""])[0], int(form.get("limit", ["20"])[0]))
        else:
            data = []
            if url.path.startswith("/loki/api/v1/query"):
                data = loki(form.get("query", [""])[0], *(int(form.get(k, ["0"])[0]) for k in ("start", "end")))
            elif url.path.startswith("/api/v1/query") and "exemplars" not in url.path:
                data = prometheus(url.path, form)
            answer = {"status": "success", "data": data}
        answer = json.dumps(answer).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)
        except ConnectionError:
            pass  # Grafana cancels a query when the page refreshes or closes

    do_POST = do_GET

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # several pages at once ask dozens of queries


def servers():
    """Prometheus, Loki and Tempo of provisioning/datasources/telemetry.yaml, on their own ports of this machine."""
    return [Server(("127.0.0.1", port), Handler) for port in (9090, 3100, 3200)]
