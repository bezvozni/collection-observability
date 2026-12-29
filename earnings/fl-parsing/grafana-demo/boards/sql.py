"""SQL text shared by the pages: time, rowid ranges, durations and numbers as SQLite expressions.

Every page reads SQLite through the frser-sqlite-datasource plugin, whose Go SQLite is 10-80 times slower
than Python's sqlite3 on a scan: these helpers keep reads to index lookups and rowid ranges.
"""

# The dashboard range in epoch seconds, as Grafana substitutes it into the query.
FROM_S = "($__from/1000)"
TO_S = "($__to/1000)"


def iso(epoch_sql):
    """Epoch seconds -> the text form of the parser time columns (UTC, comparable as text)."""
    return f"strftime('%Y-%m-%dT%H:%M:%S', {epoch_sql}, 'unixepoch')"


def epoch(text_sql):
    return f"CAST(strftime('%s', substr({text_sql},1,19)) AS INTEGER)"


def rowid_first(table, col, since, op=">="):
    """The first rowid of `table` whose `col` is `op` `since`: a binary search over rowid, 17 lookups
    instead of a scan. `col` must grow with rowid, as the first-seen time of an insert-only table does."""
    probe = f"(SELECT {col} FROM {table} WHERE rowid >= (lo + hi) / 2 ORDER BY rowid LIMIT 1) {op} {since}"
    return (f"(WITH RECURSIVE s(lo, hi) AS (SELECT 0, coalesce((SELECT max(rowid) FROM {table}), 0) + 1\n"
            f"    UNION ALL SELECT CASE WHEN {probe} THEN lo ELSE (lo + hi) / 2 END,\n"
            f"      CASE WHEN {probe} THEN (lo + hi) / 2 ELSE hi END FROM s WHERE hi - lo > 1)\n"
            f"  SELECT min(hi) FROM s)")


def rowid_since(table, col, since):
    """How many rows of `table` were added since `since` (see rowid_first)."""
    return f"(coalesce((SELECT max(rowid) FROM {table}), 0) - {rowid_first(table, col, since)} + 1)"


# Date parsing is the costly part in the plugin's SQLite: rows are first counted per minute by a text
# prefix, then only one strftime per minute turns the minute into epoch seconds.
MINUTES = "c0 AS (SELECT substr(t,1,16) AS m, count(*) AS n FROM r GROUP BY 1),"
MINUTE_EPOCH = "CAST(strftime('%s', m || ':00') AS INTEGER)"


def buckets(step):
    """Zero-filled time buckets b(time) over the dashboard range."""
    return (f"b(time) AS (SELECT ({FROM_S}/{step})*{step} UNION ALL "
            f"SELECT time+{step} FROM b WHERE time+{step} <= {TO_S})")


# Epoch seconds now. Pages compute it once in a CTE k(now) and read it as K: strftime('now') inside
# a scan is evaluated per row, and date parsing is the slow part of the plugin's SQLite.
NOW ="CAST(strftime('%s','now') AS INTEGER)"


def duration_sql(s):
    """The duration text of the former :8883 in SQL: 45 с, 12 мин, 3 ч 5 мин, 2 д 4 ч."""
    s = f"CAST({s} AS INTEGER)"
    return (f"CASE WHEN {s} < 60 THEN max(0, {s}) || ' с' WHEN {s} < 3600 THEN max(1, {s} / 60) || ' мин' "
            f"WHEN {s} < 172800 THEN ({s} / 3600) || ' ч ' || ({s} % 3600 / 60) || ' мин' "
            f"ELSE ({s} / 86400) || ' д ' || ({s} % 86400 / 3600) || ' ч' END")


K = "(SELECT now FROM k)"
NBSP = "\u00a0"


def grouped(x):
    """84274 -> '84 274' (no-break space between thousands)."""
    return f"replace(printf('%,d', {x}), ',', '{NBSP}')"


def epoch_real(text_sql):
    """ISO time with fraction and zone -> epoch seconds with the fraction: orders the events of a second."""
    return f"((julianday({text_sql}) - 2440587.5) * 86400.0)"


def size_text(b):
    return (f"CASE WHEN {b} IS NULL THEN NULL WHEN {b} < 1048576 THEN max(1, {b} / 1024) || ' КБ' "
            f"WHEN {b} < 1073741824 THEN replace(printf('%.1f', {b} / 1048576.0), '.', ',') || ' МБ' "
            f"ELSE replace(printf('%.1f', {b} / 1073741824.0), '.', ',') || ' ГБ' END")


def link_path(url):
    return f"substr({url}, instr(substr({url}, 9), '/') + 8)"


def when_sql(clock):
    """The time of a record in the PC's time zone: the clock for today, the date (14.12) for an older one, so that
    a feed that stopped does not look fresh."""
    return ("CASE WHEN date(time, 'unixepoch', 'localtime') = date('now', 'localtime') "
            f"THEN strftime('{clock}', time, 'unixepoch', 'localtime') "
            "ELSE strftime('%d.%m', time, 'unixepoch', 'localtime') END AS \"Когда\"")


def dated(sql, clock):
    """The rows of `sql` with «Когда» (when_sql) first; its column `time` stays, for the panel to hide."""
    return f"SELECT {when_sql(clock)}, * FROM (\n{sql}\n)"
