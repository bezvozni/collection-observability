"""Invented data for the visual checks: small SQLite databases with the tables the phone pages read, and a
stand-in for Prometheus and Loki. Nothing here comes from the collected sites: names and numbers are made up,
long on purpose, to try the narrow columns."""

import json
import random
import re
import sqlite3
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TITLES = ("Разработка интернет-магазина с личным кабинетом, оплатой и доставкой по всей стране",
          "Fix a small bug in a checkout form", "Senior React/TypeScript developer for a long-term SaaS dashboard project",
          "Логотип", "Telegram-бот для записи клиентов с напоминаниями и оплатой", "Data entry, 200 rows",
          "payment_gateway_integration_module_for_marketplace_v2 refactoring")
SHARED = """
CREATE TABLE files(url TEXT PRIMARY KEY, sha256 TEXT, path TEXT, bytes INTEGER, content_type TEXT, downloaded_at TEXT);
CREATE TABLE queue(url TEXT PRIMARY KEY, kind TEXT, status TEXT, attempts INTEGER, ready_at REAL, error TEXT,
  added_at TEXT, done_at TEXT);"""


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fill(db, table, rows):
    db.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * len(rows[0]))})", rows)


def database(folder, name, schema):
    db = sqlite3.connect(folder / f"{name}.sqlite")
    db.executescript(schema)
    return db


def journals(db, tables, times):
    """The version tables of a platform that only the verdict reads: a row per time."""
    for table in tables:
        db.execute(f"CREATE TABLE {table}(version_id INTEGER PRIMARY KEY, observed_at TEXT)")
        db.executemany(f"INSERT INTO {table}(observed_at) VALUES (?)", [(iso(t),) for t in times])


def databases(folder, now=None):
    """The four databases. Upwork and Trends write now, Freelancehunt stands for 3 hours, Fiverr wrote 7 minutes
    ago: «Идёт ли сбор» shows each colour."""
    now = now or time.time()
    folder = Path(folder)

    def times(last, step=240, count=300):
        return [now - last - step * i for i in range(count)][::-1]

    db = database(folder, "upwork", SHARED + """
CREATE TABLE job_version(version_id INTEGER PRIMARY KEY, observed_at TEXT);
CREATE TABLE job_card(job_id TEXT PRIMARY KEY, first_seen_at TEXT, published_at TEXT, page INTEGER, position INTEGER,
  title TEXT, contract_type TEXT, budget_cents INTEGER, hourly_min_cents INTEGER, hourly_max_cents INTEGER);""")
    seen = times(40)
    db.executemany("INSERT INTO job_version(observed_at) VALUES (?)", [(iso(t),) for t in seen])
    fill(db, "job_card", [(f"~02{i}", iso(t), iso(t - 90), 1, i % 50 + 1, TITLES[i % len(TITLES)],
                           *(("fixed", 1000000, None, None) if i % 2 else ("hourly", None, 12500, 15000)))
                          for i, t in enumerate(seen)])
    fill(db, "queue", [(f"u{i}", "job", "done", 1, t, None, iso(t), iso(t)) for i, t in enumerate(seen)])
    db.commit()

    db = database(folder, "freelancehunt", SHARED + """
CREATE TABLE project(project_id INTEGER PRIMARY KEY, first_seen_at TEXT, current_version_id INTEGER);
CREATE TABLE project_version(version_id INTEGER PRIMARY KEY, project_id INTEGER, observed_at TEXT, url TEXT, title TEXT,
  budget_cents INTEGER, currency TEXT, employer_login TEXT);
CREATE TABLE bid_version(version_id INTEGER PRIMARY KEY, bid_id INTEGER, project_id INTEGER, observed_at TEXT);""")
    seen = times(3 * 3600)
    fill(db, "project", [(i, iso(t), i) for i, t in enumerate(seen, 1)])
    fill(db, "project_version", [(i, i, iso(t), f"https://example.com/{i}", TITLES[i % len(TITLES)],
                                  None if i % 3 == 0 else 15000000, "UAH", "client") for i, t in enumerate(seen, 1)])
    fill(db, "bid_version", [(i, i, i, iso(t)) for i, t in enumerate(seen, 1)])
    journals(db, ("project_page_version", "freelancer_version", "employer_version", "work_version", "review_version"), seen)
    fill(db, "queue", [(f"u{i}", "project", "done", 1, t, None, iso(t), iso(t)) for i, t in enumerate(seen)])
    db.commit()

    db = database(folder, "fiverr", SHARED + """
CREATE TABLE gig_version(version_id INTEGER PRIMARY KEY, gig_id INTEGER, observed_at TEXT, title TEXT, url TEXT,
  seller_username TEXT, min_price_cents INTEGER, reviews_count INTEGER);
CREATE TABLE listing_page_version(version_id INTEGER PRIMARY KEY, observed_at TEXT, path TEXT, filters TEXT);
CREATE TABLE listing_page_gig(version_id INTEGER, gig_id INTEGER);""")
    seen = times(7 * 60)
    # A gig every 5 hours: «Новые гиги» shows the clock of today's gigs and the date of older ones.
    fill(db, "gig_version", [(i, i, iso(t), "I will " + TITLES[i % len(TITLES)], f"https://example.com/{i}", "seller",
                              500 * (i % 9 + 1), i) for i, t in enumerate(times(7 * 60, step=5 * 3600), 1)])
    fill(db, "listing_page_version", [(i, iso(t), "/categories/x/logo-design", "filter=new")
                                      for i, t in enumerate(seen, 1)])
    journals(db, ("seller_version", "review_version", "portfolio_project_version"), seen)
    fill(db, "queue", [(f"u{i}", "gig", "done", 1, t, None, iso(t), iso(t)) for i, t in enumerate(seen)])
    db.commit()

    # The tables of google-trends trends/db/schema.py that «Google Trends» reads.
    db = database(folder, "trends", """
CREATE TABLE query(term TEXT PRIMARY KEY, parent TEXT, depth INTEGER, state TEXT, added REAL);
CREATE TABLE edge(parent TEXT, child TEXT, discovered REAL, PRIMARY KEY(parent, child));
CREATE TABLE batch(id INTEGER PRIMARY KEY, term TEXT, provider TEXT, fetched REAL, rows INTEGER);
CREATE TABLE weight(term TEXT PRIMARY KEY, value REAL, anchor TEXT, measured REAL);
CREATE TABLE related_response(id INTEGER PRIMARY KEY, parent TEXT, provider TEXT, fetched REAL);
CREATE TABLE related_edge(response_id INTEGER, parent TEXT, child TEXT);
CREATE TABLE route_pause(key TEXT PRIMARY KEY, until REAL);
CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE branch_root(term TEXT PRIMARY KEY);
INSERT INTO branch_root VALUES ('vpn'), ('website builder');""")
    seen = times(70)
    terms = [f"{('best vpn for streaming', 'vpn', 'how to build a website for a small business')[i % 3]} {i}"
             for i in range(len(seen))]
    fill(db, "query", [(term, "vpn", i % 5, ("done", "pending", "failed")[i % 3], t)
                       for i, (term, t) in enumerate(zip(terms, seen))])
    fill(db, "batch", [(i, term, ("tor-1", "psiphon-de", "warp-1", "hide-me-2")[i % 4], t, 53)
                       for i, (term, t) in enumerate(zip(terms, seen), 1)])
    fill(db, "weight", [(term, 0.5, "vpn", t) for term, t in zip(terms, seen)])
    fill(db, "related_response", [(i, term, "tor-1", t) for i, (term, t) in enumerate(zip(terms, seen), 1)])
    fill(db, "route_pause", [("gateway", now + 1500)])
    fill(db, "setting", [("gateway_pause_reason", "gateway unavailable")])
    db.commit()


# The series a PromQL answer holds, by what the expression groups on: (pattern, label sets), the first match wins.
SOLVERS = [("capsolver", "external_bridge_unavailable"), ("capsolver", "ERROR_CAPTCHA_UNSOLVABLE"),
           ("captcha_ai", "external_bridge_unavailable"), ("the_impulse", "timeout")]
KINDS = [("job", "заказ"), ("head", "свежая выдача")]
SERIES = (
    (r"sum by \(gateway_solver, error_type\)", [{"gateway_solver": s, "error_type": e} for s, e in SOLVERS]),
    (r"sum by \(parser_task_kind, error_type\)", [
        {"parser_task_kind": kind, "Вид": name, "error_type": error}
        for kind, name in KINDS for error in ("503", "request_failed:ConnectionError", "attempts_exhausted")]),
    (r"sum by \(parser_outcome\)", [{"parser_outcome": o} for o in
                                    ("done", "unchanged", "retry", "postponed", "failed", "unavailable")]),
    (r"", [{}]),
)
LOG = ("collector started", "gateway unavailable, waiting 300 s: http://127.0.0.1:18890/v1/fetch refused the connection",
       "page given up after 5 attempts: https://example.com/a/very/long/path/without/any/space/in/it/at/all/12345678")


def prometheus(path, form):
    expr = form.get("query", [""])[0]
    labels = next(labels for pattern, labels in SERIES if re.search(pattern, expr))
    if expr.startswith("label_replace(") and '"$1 $2", "error_type"' in expr:  # phone.worded
        labels = [{k: v.replace("_", " ").replace(":", ": ") if k == "error_type" else v for k, v in m.items()}
                  for m in labels]
    seeded = random.Random(expr)
    base = [seeded.randint(3, 1300) for _ in labels]
    if "query_range" not in path:
        now = time.time()
        return {"resultType": "vector", "result": [{"metric": m, "value": [now, str(b)]} for m, b in zip(labels, base)]}
    start, end, step = (float(form[key][0]) for key in ("start", "end", "step"))
    points = [start + step * i for i in range(int((end - start) / step) + 1)]
    return {"resultType": "matrix", "result": [
        {"metric": m, "values": [[t, str(round(b / 100 * seeded.uniform(0.5, 1.5), 2))] for t in points]}
        for m, b in zip(labels, base)]}


def loki():
    now = time.time_ns()
    values = [[str(now - i * 1800 * 10**9), mark + LOG[i % len(LOG)]]
              for i, mark in enumerate(("", "⚠ ", "✖ ", "", "⚠ ", "✖ "))]
    return {"resultType": "streams", "result": [{"stream": {"service_name": "parser"}, "values": values}]}


class Handler(BaseHTTPRequestHandler):
    """The few answers Grafana's Prometheus and Loki sources need for the pages."""

    def do_GET(self):
        url = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        form = {**parse_qs(url.query), **parse_qs(body)}
        data = []
        if url.path.startswith("/loki/api/v1/query"):
            data = loki()
        elif url.path.startswith("/api/v1/query") and "exemplars" not in url.path:
            data = prometheus(url.path, form)
        answer = json.dumps({"status": "success", "data": data}).encode()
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


def servers():
    """Prometheus and Loki of provisioning/datasources/telemetry.yaml, on their own ports of this machine."""
    return [ThreadingHTTPServer(("127.0.0.1", port), Handler) for port in (9090, 3100)]
