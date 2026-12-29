"""The phrase map of trends.sqlite shared by «Ветки Trends» and «Находки Trends» (D-052): the topic
decision and closeness of a phrase, the pick of the day, and their tables."""

from boards.grafana import ds, panel, target, value_colors, width


# The Google Trends collector's own database, read only: its live process drawn so that an outsider
# understands it (DASHBOARDS.md, «Как оформлять страницы»). Its times are REAL epoch seconds. Tables
# with payload JSON (comparison, related_response) are read by id or by small time ranges only: a
# scan of comparison.measured alone takes over a second. The plugin's SQLite is 10-50 times slower than
# sqlite3 on a full scan (count(*) of query: 0.55 s against 0.007 s; ORDER BY added LIMIT 40: 3.2 s against
# 0.23 s by rowid), so the newest rows are taken by rowid, which grows with every insert or replace.
TRENDS = ds("trends")


# The phrase map is a tree: query.parent is the phrase that first led to a phrase and query.depth its step
# from the seed; edge keeps every phrase that leads to it (cross-links); decision says whether a phrase is still
# on the seed's topic (the tier the collector itself reads, set by its analyst; grey = waiting for the judge) and
# mark name 'embed' how close it is to the seed. The finds of the day are picked by a hash of the local day
# number: the same all day, new after midnight.
TREND_DAY = "CAST(julianday('now', 'localtime') AS INTEGER)"
TIERS = {"по теме": "green", "в стороне": "orange", "не оценены": "#8e8e8e"}
MONTHS = ("янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек")
MONTHS_FULL = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
               "ноябрь", "декабрь")


def daily(key):
    """A pseudo-random order of an integer key that is the same all day and new after local midnight."""
    return f"(({key}) * ({TREND_DAY} * 7919 % 1000003 + 1) % 1000003)"


def tier_sql(term):
    """The latest topic decision of a phrase: по теме, в стороне or не оценены (no decision, or grey: the judge
    waits). `term` must be qualified (q.term): a bare `term` is decision.term inside the subquery."""
    return (f"coalesce((SELECT CASE tier WHEN 'main' THEN 'по теме' WHEN 'lower' THEN 'в стороне' END "
            f"FROM decision WHERE term = {term} ORDER BY decided_at DESC LIMIT 1), 'не оценены')")


def closeness_sql(term):
    """The latest embedding cosine of a phrase to its seed (mark name 'embed'). `term` must be qualified.
    `+name` keeps SQLite on the primary key (term first) instead of the index by name, which reads every
    embedding mark per phrase: the tree of 3 600 phrases takes 0.06 s instead of 1.8 s."""
    return f"(SELECT value FROM mark WHERE +name = 'embed' AND term = {term} ORDER BY at DESC LIMIT 1)"


def month_sql(date, names=MONTHS):
    return "CASE strftime('%m', " + date + ") " + " ".join(
        f"WHEN '{i + 1:02d}' THEN '{n}'" for i, n in enumerate(names)) + " END"


def tier_column(name, px):
    return width(name, px, **{"custom.cellOptions": {"type": "color-text"}, "mappings": value_colors(TIERS)})


# A flexible column may shrink to 80 px (Grafana's 150 makes narrow panels scroll sideways); headers wrap.
TABLE_DEFAULTS = {"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True, "minWidth": 80,
                             "wrapHeaderText": True}}
TABLE_OPTIONS = {"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}
CLOSENESS = {"unit": "percentunit", "decimals": 0}


def wrapped(name):
    """A column of whole phrases: a long one takes a second line instead of being cut."""
    return {"matcher": {"id": "byName", "options": name},
            "properties": [{"id": "custom.cellOptions", "value": {"type": "auto", "wrapText": True}}]}


CHANGE = "Конец года к началу"


def sparkline_table(title, description, sql, labels, color):
    """Weekly series per phrase as one table row with a sparkline: partition by the label columns, then
    «time series to table»."""
    return panel(
        "table", title, description, [target("A", TRENDS, sql)], TRENDS,
        defaults={**TABLE_DEFAULTS, "min": 0},
        overrides=[width("Интерес за год", 220, color={"mode": "fixed", "fixedColor": color},
                         **{"custom.cellOptions": {"type": "sparkline", "hideValue": True}}),
                   width(CHANGE, 150)],
        options=TABLE_OPTIONS,
        transformations=[
            {"id": "partitionByValues", "options": {"fields": list(labels), "keepFields": False,
                                                    "naming": {"asLabels": True}}},
            {"id": "timeSeriesTable", "options": {"A": {"stat": "lastNotNull"}}},
            {"id": "renameByRegex", "options": {"regex": "^Trend #.*", "renamePattern": "Интерес за год"}},
            {"id": "organize", "options": {"renameByName": labels}}])
