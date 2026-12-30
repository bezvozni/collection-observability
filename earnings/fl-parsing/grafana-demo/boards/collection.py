"""«Сбор» (D-034): is collection going, by the journals of the platform databases, and its alert rules."""

from boards.grafana import (DASHBOARD_DS, EXPR, MIXED, Board, annotation, dashboard, ds, fit, fixed_color, panel,
                            target, thresholds, ts_options)
from boards.nav import LINKS
from boards.platforms import (ACTIVE, COLORS, PAUSE_COLOR, PAUSED, PLATFORMS, SHORT, STALL_MINUTES, STALL_SECONDS, WINDOW,
                              entities, journal, standing)
from boards.sql import (FROM_S, MINUTE_EPOCH, MINUTES, NOW, TO_S, buckets, duration_sql, epoch, iso, rowid_first,
                        rowid_since)
from boards.trends_map import TRENDS


def since_cond(t, since_sql):
    """Rows of journal or entity table `t` from `since_sql` on. A version table is read as a rowid range
    (rowid_first): no time index, and version_id grows with observed_at (platforms «ordered»)."""
    cond = f"{t['col']} >= {since_sql}"
    if t["ordered"]:
        cond = f"rowid >= {rowid_first(t['table'], t['col'], since_sql)} AND " + cond
    return cond


def last_sql(t):
    """The newest time of a table: the last rowid of a version table, else max()."""
    if t["ordered"]:
        return f"(SELECT {t['col']} FROM {t['table']} ORDER BY rowid DESC LIMIT 1)"
    return f"(SELECT max({t['col']}) FROM {t['table']})"


def union_times(tables, since_sql):
    parts = []
    for t in tables:
        parts.append(f"SELECT {t['col']} AS t FROM {t['table']} WHERE {since_cond(t, since_sql)}")
    return "\n  UNION ALL ".join(parts)


def series_sql(tables, step, name):
    """Rows per bucket of `step` seconds, zero-filled, one value column `name`."""
    since = iso(f"({FROM_S}/{step})*{step}")
    return (f"WITH RECURSIVE {buckets(step)},\n"
            f"r(t) AS (\n  {union_times(tables, since)}),\n"
            f"{MINUTES}\n"
            f"c AS (SELECT {MINUTE_EPOCH}/{step}*{step} AS time, sum(n) AS n FROM c0 GROUP BY 1)\n"
            f"SELECT b.time AS time, coalesce(c.n, 0) AS \"{name}\" FROM b LEFT JOIN c USING(time) ORDER BY 1")


def pivot_sql(p, step):
    """Wide frame for the heatmap: time + one column per journal table of the platform."""
    since = iso(f"({FROM_S}/{step})*{step}")
    parts, cols = [], []
    for i, t in enumerate(journal(p)):
        parts.append(f"SELECT {i} AS k, {t['col']} AS t FROM {t['table']} WHERE {since_cond(t, since)}")
        cols.append(f"coalesce(sum(CASE WHEN c.k = {i} THEN c.n END), 0) AS \"{SHORT[p['id']]} · {t['label']}\"")
    union = "\n  UNION ALL ".join(parts)
    return (f"WITH RECURSIVE {buckets(step)},\n"
            f"r(k, t) AS (\n  {union}),\n"
            f"c0 AS (SELECT k, substr(t,1,16) AS m, count(*) AS n FROM r GROUP BY 1, 2),\n"
            f"c AS (SELECT k, {MINUTE_EPOCH}/{step}*{step} AS time, sum(n) AS n FROM c0 GROUP BY 1, 2)\n"
            f"SELECT b.time AS time, " + ", ".join(cols) +
            "\nFROM b LEFT JOIN c USING(time) GROUP BY b.time ORDER BY 1")


def minutes_since_sql(p):
    maxes = " UNION ALL ".join(f"SELECT {last_sql(t)} AS t" for t in journal(p))
    return (f"SELECT (strftime('%s','now') - {epoch('max(t)')}) / 60.0 AS \"{p['title']}\" "
            f"FROM ({maxes})")


def gaps_sql(p):
    """Region annotations: pauses of journal writes >= STALL_SECONDS inside the range."""
    since = iso(f"{FROM_S} - 3600")
    return (f"WITH r(t) AS (\n  {union_times(journal(p), since)}),\n"
            f"s AS (SELECT {MINUTE_EPOCH} AS e FROM (SELECT DISTINCT substr(t,1,16) AS m FROM r)),\n"
            f"g AS (SELECT lag(e) OVER (ORDER BY e) AS a, e AS z FROM s)\n"
            f"SELECT a AS time, z AS timeEnd, '{p['title']}: записей журнала не было ' || ((z - a) / 60) || ' мин' AS text, "
            f"'{p['id']}' AS tags FROM g\n"
            f"WHERE z - a >= {STALL_SECONDS} AND z >= {FROM_S} AND a <= {TO_S}\n"
            f"UNION ALL\n"
            f"SELECT max(e) AS time, CAST(strftime('%s','now') AS INTEGER) AS timeEnd, '{p['title']}: записей журнала нет уже ' || "
            f"((strftime('%s','now') - max(e)) / 60) || ' мин' AS text, '{p['id']}' AS tags FROM s\n"
            f"HAVING strftime('%s','now') - max(e) >= {STALL_SECONDS}")


SEEN_WIDTH = fit(78, filterable=True)  # «29.12 14:55» and the header «Сохранена»

# «Что в базах»: what the databases hold, each by its own index.
CURRENT = "(SELECT * FROM {0} ORDER BY {1} DESC LIMIT {2}) t LEFT JOIN {0}_version v ON v.version_id = t.current_version_id"
UPWORK_JOBS_SQL = (
    "SELECT t.first_seen_at AS seen, v.title, v.url, v.contract_type AS model,\n"
    "  CASE WHEN v.contract_type = 'hourly' THEN v.hourly_max_cents ELSE v.budget_cents END / 100.0 AS usd,\n"
    "  v.client_country AS country, v.availability, v.published_at AS published\n"
    f"FROM {CURRENT.format('job', 'rowid', 100)} ORDER BY t.first_seen_at DESC")
UPWORK_MODEL_SQL = ("SELECT sum(contract_type = 'hourly') AS \"почасовая\", sum(contract_type = 'fixed') AS \"фикс\", "
                    "sum(contract_type IS NULL) AS \"не указан\" FROM job_current")
UPWORK_BUDGET_SQL = ("SELECT budget_cents / 100.0 AS \"Бюджет, $\" FROM job_current "
                     "WHERE contract_type = 'fixed' AND budget_cents > 0 AND budget_cents <= 300000")
UPWORK_COUNTRY_SQL = (
    "SELECT v.client_country AS country, count(*) AS jobs\n"
    f"FROM {CURRENT.format('job', 'rowid', 1000)}\n"
    "WHERE v.client_country IS NOT NULL GROUP BY 1 ORDER BY 2 DESC")
FH_PROJECTS_SQL = (
    "SELECT t.first_seen_at AS seen, v.title, v.url,\n"
    "  CASE WHEN v.budget_cents IS NULL THEN NULL ELSE printf('%g', v.budget_cents / 100.0) || ' ' || coalesce(v.currency, '') END AS budget,\n"
    "  (SELECT count(DISTINCT b.bid_id) FROM bid_version b WHERE b.project_id = t.project_id) AS bids,\n"
    "  v.employer_login AS employer\n"
    f"FROM {CURRENT.format('project', 'first_seen_at', 100)} ORDER BY t.first_seen_at DESC")
FH_BIDDERS_SQL = (
    "SELECT freelancer_login AS freelancer, count(DISTINCT bid_id) AS bids FROM bid_version\n"
    "WHERE freelancer_login IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 15")
FIVERR_GIGS_SQL = (
    "SELECT t.first_seen_at AS seen, v.title, v.url, v.seller_username AS seller,\n"
    "  coalesce((SELECT s.name FROM subcategory s WHERE s.subcategory_id = v.subcategory_id),\n"
    "           (SELECT c.name FROM category c WHERE c.category_id = v.category_id)) AS category,\n"
    "  (SELECT count(DISTINCT r.review_id) FROM review_version r WHERE r.gig_id = t.gig_id) AS reviews\n"
    f"FROM {CURRENT.format('gig', 'first_seen_at', 100)} ORDER BY t.first_seen_at DESC")
FIVERR_CATEGORIES_SQL = (
    "SELECT coalesce(c.name, CASE WHEN g.category_id IS NULL THEN 'без категории'\n"
    "                        ELSE 'категория ' || g.category_id || ' без названия' END) AS category, count(*) AS gigs\n"
    "FROM gig_current g LEFT JOIN category c ON c.category_id = g.category_id\n"
    "GROUP BY 1 ORDER BY 2 DESC LIMIT 15")


def pause_reason(uid):
    return ("остановили намеренно, " if uid in PAUSED else "") + "нет новых записей "


def trends_verdict_sql(i):
    """The row of Google Trends in the columns of db_verdict_sql; a record is an answer of Google."""
    idle = "(k.now - l.t)"

    def since(seconds):
        first = rowid_first("batch", "fetched", f"{NOW} - {seconds}")
        return f"(SELECT count(*) FROM batch WHERE id >= {first} AND fetched >= {NOW} - {seconds})"
    return (f"WITH k(now) AS (SELECT {NOW}), l(t) AS (SELECT (SELECT fetched FROM batch ORDER BY id DESC LIMIT 1))\n"
            f"SELECT {i} AS ord, 'Google Trends' AS \"Площадка\",\n"
            f"  CASE WHEN l.t IS NULL THEN 'нет данных' WHEN {idle} >= {STALL_SECONDS} THEN 'стоит' ELSE 'идёт' END AS \"Сбор\",\n"
            f"  CASE WHEN {idle} >= {STALL_SECONDS} THEN 'нет новых ответов ' || {duration_sql(idle)} ELSE '' END AS \"Причина\",\n"
            f"  max(0, {idle}) / 60.0 AS \"Последняя запись\", {since(3600)} AS \"Записей за час\",\n"
            f"  {since(86400)} AS \"Записей за сутки\"\nFROM k, l")


def trends_series_sql(step):
    """Answers of Google per bucket of `step` seconds, zero-filled."""
    since = f"({FROM_S}/{step})*{step}"
    return (f"WITH RECURSIVE {buckets(step)},\n"
            f"c AS (SELECT CAST(fetched AS INTEGER)/{step}*{step} AS time, count(*) AS n FROM batch\n"
            f"  WHERE id >= {rowid_first('batch', 'fetched', since)} GROUP BY 1)\n"
            f"SELECT b.time AS time, coalesce(c.n, 0) AS \"Google Trends\" FROM b LEFT JOIN c USING(time) ORDER BY 1")


def db_verdict_sql(p, i):
    """«Сбор по базам площадок» for one platform: one row, the journal rules of the former :8883 (D-025).

    Version tables have no time index: their newest time is the last rowid and the counts are rowid
    ranges (rowid_first); the queue is read once. "now" is computed once: strftime('now') inside a scan is
    evaluated per row, and date parsing is the slow part of the plugin's SQLite.
    """
    def counts(t):
        if t["ordered"]:
            return (f"SELECT {last_sql(t)} AS t, {rowid_since(t['table'], t['col'], '(SELECT h FROM k)')} AS h1, "
                    f"{rowid_since(t['table'], t['col'], '(SELECT d FROM k)')} AS d1")
        return (f"SELECT max({t['col']}) AS t, sum({t['col']} >= (SELECT h FROM k)) AS h1, "
                f"sum({t['col']} >= (SELECT d FROM k)) AS d1 FROM {t['table']}")
    per_table = " UNION ALL ".join(counts(t) for t in journal(p))
    idle = "k.now - l.last_t"
    return (f"WITH k(now, h, d) AS (SELECT n, {iso(f'n - {WINDOW}')}, {iso('n - 86400')} FROM (SELECT {NOW} AS n)),\n"
            f"l(last_t, h1, d1) AS (SELECT {epoch('max(t)')}, sum(h1), sum(d1) FROM ({per_table}))\n"
            f"SELECT {i} AS ord, '{p['title']}' AS \"Площадка\",\n"
            f"  CASE WHEN l.last_t IS NULL THEN 'нет данных' WHEN {idle} >= {STALL_SECONDS} THEN '{standing(p['id'])}' ELSE 'идёт' END AS \"Сбор\",\n"
            f"  CASE WHEN l.last_t IS NULL THEN 'в журналах снимков базы нет записей'\n"
            f"    WHEN {idle} >= {STALL_SECONDS} THEN '{pause_reason(p['id'])}' || {duration_sql(idle)} ELSE '' END AS \"Причина\",\n"
            f"  max(0, {idle}) / 60.0 AS \"Последняя запись\", coalesce(l.h1, 0) AS \"Записей за час\",\n"
            f"  coalesce(l.d1, 0) AS \"Записей за сутки\"\n"
            f"FROM k, l")


def color_overrides(names_to_ids):
    return [{"matcher": {"id": "byName", "options": name},
             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": COLORS[pid]}}]}
            for name, pid in names_to_ids]


def platform_overrides():
    return color_overrides([(p["title"], p["id"]) for p in PLATFORMS] + [("Google Trends", "trends")])


def bar_gauge_options(display_mode, values=False):
    """Horizontal bars with the name on the left: a bar a field, or a bar a row with `values`."""
    return {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": values},
            "orientation": "horizontal", "displayMode": display_mode, "showUnfilled": True,
            "valueMode": "color", "namePlacement": "left", "sizing": "manual",
            "minVizHeight": 16, "maxVizHeight": 32}


def page():
    d = Board()
    d.row("Идёт ли сбор: базы площадок")
    minutes = {"unit": "m", "decimals": 0}  # no colour: a pause would be red (D-075), the verdict beside it has one
    # Headers wrap instead of being cut; long cells open in full with the inspect button.
    wrap = {"custom": {"align": "auto", "inspect": True, "wrapHeaderText": True,
                       "cellOptions": {"type": "auto", "wrapText": True}}}
    one_line = {"custom": {"align": "auto", "inspect": True, "wrapHeaderText": True, "cellOptions": {"type": "auto"}}}

    def minutes_column(name, title):
        return {"matcher": {"id": "byName", "options": name},
                "properties": [{"id": "displayName", "value": title}, {"id": "custom.width", "value": 100}]
                + [{"id": k, "value": v} for k, v in minutes.items()]}

    d.add(panel(
        "table", "Сбор по базам площадок",
        f"Вердикт только по базам площадок, правило бывшей сводки :8883 (D-025): стоит — в журналах базы нет новых "
        f"записей {STALL_MINUTES} мин и дольше, иначе идёт. Рост — записи журнала за час и за сутки. Ошибки "
        "сборщиков (задания, капча, шлюз, инциденты) этот вердикт не учитывает. На паузе — сбор остановили намеренно, это "
        "не поломка (D-075). Запросы к базам склеены "
        "трансформацией Merge.",
        [target(chr(65 + i), ds(p["id"]), db_verdict_sql(p, 2 * i), time_cols=()) for i, p in enumerate(PLATFORMS)]
        + [target("T", TRENDS, trends_verdict_sql(1), time_cols=())],  # after Upwork
        MIXED, defaults=wrap,
        overrides=[
            {"matcher": {"id": "byName", "options": "Площадка"}, "properties": [{"id": "custom.width", "value": 120}]},
            {"matcher": {"id": "byName", "options": "Сбор"},
             "properties": [{"id": "custom.width", "value": 90},
                            # Coloured text, not a coloured cell: Grafana writes white on the green background,
                            # 2.1:1 by axe-core where WCAG AA needs 4.5:1; green text on the panel is 8:1.
                            {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                            {"id": "mappings", "value": [{"type": "value", "options": {
                                "идёт": {"color": "green", "index": 0}, "стоит": {"color": "red", "index": 1},
                                "нет данных": {"color": "gray", "index": 2},
                                "на паузе": {"color": PAUSE_COLOR, "index": 3}}}]}]},
            minutes_column("Последняя запись", "Последняя запись, мин"),
            {"matcher": {"id": "byRegexp", "options": "/^Записей/"},
             "properties": [{"id": "custom.width", "value": 100}, {"id": "unit", "value": "short"}]},
        ],
        options={"showHeader": True, "cellHeight": "md"},
        transformations=[{"id": "merge", "options": {}},
                         {"id": "sortBy", "options": {"sort": [{"field": "ord"}]}},
                         {"id": "organize", "options": {"excludeByName": {"ord": True}}}]), 16, 8, x=0)
    d.add(panel(
        "text", "Что учитывает вердикт",
        "Пояснение к таблице слева.", [], None,
        options={"mode": "markdown", "content": (
            "**Вердикт неполный: только по базам.** «Стоит» — нет новых записей журнала "
            f"{STALL_MINUTES} минут; «идёт» — записи появляются.\n\n"
            "Ошибки заданий, капчи, шлюза и инциденты здесь не видны: их считала шина событий, она снята "
            "(D-042). Ход сборщиков — на «Сейчас». Поэтому «идёт» не значит «без ошибок».")}),
          8, 8, x=16, newline=True)

    d.row("Алерты: базы")
    d.add(panel("alertlist", "Алерты",
                "Правила алертинга Grafana, группа «Сбор: базы»: считаются на "
                "сервере раз в минуту без открытой страницы. Уведомления никуда не отправляются: контактов нет, "
                "почта выключена.",
                [], None,
                options={"viewMode": "list", "groupMode": "default", "groupBy": [], "maxItems": 20,
                         "sortOrder": 3, "dashboardAlerts": False, "alertName": "", "alertInstanceLabelFilter": "",
                         "showInstances": True, "folder": None,
                         "stateFilter": {"firing": True, "pending": True, "noData": True, "normal": False,
                                         "error": True, "recovering": True}}), 24, 7, x=0, newline=True)

    d.row("Записи журнала и базы")

    journal_chart = d.add(panel(
        "timeseries", "Записи журнала по 10 минут",
        "Базы работающих сборщиков на одном графике; тех, что на паузе, здесь нет. Пустые интервалы заполнены нулями (рекурсивный SQL). "
        "Аннотации сверху: простои из самих баз и смены состояния алертов.",
        [target(chr(65 + i), ds(p["id"]), series_sql(journal(p), 600, p["title"]))
         for i, p in enumerate(ACTIVE)] + [target("T", TRENDS, trends_series_sql(600))], MIXED,
        defaults={"unit": "short", "custom": {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 12,
                                              "showPoints": "never", "spanNulls": False}},
        overrides=platform_overrides(), options=ts_options()), 16, 9, x=0)

    d.add(panel("bargauge", "Размер баз",
                "Bar gauge: PRAGMA page_count × page_size каждой базы.",
                [target(chr(65 + i), ds(p["id"]),
                        f"SELECT page_count * page_size AS \"{p['title']}\" FROM pragma_page_count(), pragma_page_size()")
                 for i, p in enumerate(PLATFORMS)],
                MIXED,
                defaults={"unit": "bytes", "decimals": 1, "min": 0, "color": {"mode": "continuous-GrYlRd"}},
                options=bar_gauge_options("gradient")), 8, 9, x=16, newline=True)

    d.add(panel("state-timeline", "Сбор: идёт · медленно · стоит",
                "State timeline на данных графика выше (источник «-- Dashboard --», без новых запросов): "
                "каждые 10 минут без записей журнала — «стоит», меньше 30 — «медленно».",
                [{"refId": "A", "datasource": DASHBOARD_DS, "panelId": journal_chart["id"], "withTransforms": True}],
                DASHBOARD_DS,
                defaults={"color": {"mode": "fixed", "fixedColor": "green"},
                          "custom": {"fillOpacity": 80, "lineWidth": 0},
                          "mappings": [
                              {"type": "value", "options": {"0": {"text": "стоит", "color": "red", "index": 0}}},
                              {"type": "range", "options": {"from": 1, "to": 29,
                                                            "result": {"text": "медленно", "color": "yellow", "index": 1}}},
                              {"type": "range", "options": {"from": 30, "to": 1e12,
                                                            "result": {"text": "идёт", "color": "green", "index": 2}}}]},
                options={"mergeValues": True, "showValue": "never", "alignValue": "left", "rowHeight": 0.8,
                         "legend": {"showLegend": True, "displayMode": "list", "placement": "bottom"},
                         "tooltip": {"mode": "single"}}), 24, 6, newline=True)

    d.row("Тепловая карта и новые сущности (запросы тяжелее: строка свёрнута)", collapsed=True)
    d.add(panel("heatmap", "Тепловая карта: записи журнала по таблицам за полчаса",
                "Heatmap: каждая строка карты — таблица журнала, цвет — сколько строк в ней появилось за 30 минут. "
                "Три запроса склеены трансформацией «Join by field» по времени.",
                [target(chr(65 + i), ds(p["id"]), pivot_sql(p, 1800)) for i, p in enumerate(PLATFORMS)], MIXED,
                defaults={"custom": {"scaleDistribution": {"type": "linear"}, "hideFrom": {"legend": False, "tooltip": False, "viz": False}}},
                options={"calculate": False, "cellGap": 1, "cellValues": {"unit": "short", "decimals": 0},
                         "color": {"mode": "scheme", "scheme": "Oranges", "scale": "exponential", "exponent": 0.4,
                                   "fill": "dark-orange", "steps": 64, "reverse": False},
                         "exemplars": {"color": "rgba(255,0,255,0.7)"},
                         "filterValues": {"le": 1e-9},
                         "legend": {"show": True},
                         "rowsFrame": {"layout": "auto"},
                         "tooltip": {"mode": "single", "yHistogram": False, "showColorScale": True},
                         "yAxis": {"axisPlacement": "left", "reverse": True}},
                transformations=[{"id": "joinByField", "options": {"byField": "time", "mode": "outer"}}]),
          24, 11, newline=True)

    d.add(panel("timeseries", "Новые сущности по часам",
                "Столбцы с накоплением (stacking): уникальные проекты, гиги, вакансии и т. п. по first_seen_at.",
                [target(chr(65 + i), ds(p["id"]), series_sql(entities(p), 3600, p["title"]))
                 for i, p in enumerate(PLATFORMS)], MIXED,
                defaults={"unit": "short", "custom": {"drawStyle": "bars", "fillOpacity": 80, "lineWidth": 1,
                                                      "stacking": {"mode": "normal", "group": "A"}}},
                overrides=platform_overrides(), options=ts_options(("sum", "max"))), 16, 8, x=0)

    d.add(panel("bargauge", "Сущностей всего",
                "Bar gauge по всем таблицам сущностей трёх баз; count(*) идёт по самому узкому индексу.",
                [target(chr(65 + i), ds(p["id"]),
                        "SELECT " + ", ".join(f"(SELECT count(*) FROM {t['table']}) AS \"{SHORT[p['id']]} · {t['label']}\""
                                              for t in entities(p)))
                 for i, p in enumerate(PLATFORMS)], MIXED,
                defaults={"unit": "short", "decimals": 0, "min": 0, "color": {"mode": "continuous-BlPu"}},
                options=bar_gauge_options("lcd")), 8, 8, x=16, newline=True)

    d.row("Последние записи и разрезы (строка свёрнута)", collapsed=True)
    d.add(panel("table", "Upwork: последние 100 вакансий",
                "Таблица: ссылка на вакансию (data link), бюджет — шкала внутри ячейки, тип оплаты — цветом, "
                "фильтры по столбцам. Страна заказчика — со страницы вакансии.",
                [target("A", ds("upwork"), UPWORK_JOBS_SQL, time_cols=("seen", "published"))], ds("upwork"),
                defaults={"custom": {"filterable": True, "align": "auto", "cellOptions": {"type": "auto"}}},
                overrides=[
                    {"matcher": {"id": "byName", "options": "title"},
                     "properties": [{"id": "displayName", "value": "Вакансия"}, {"id": "custom.minWidth", "value": 120},
                                    {"id": "links", "value": [{"title": "Открыть на Upwork", "url": "${__data.fields.url}",
                                                               "targetBlank": True}]}]},
                    {"matcher": {"id": "byName", "options": "url"},
                     "properties": [{"id": "custom.hidden", "value": True}]},
                    {"matcher": {"id": "byName", "options": "seen"},
                     "properties": [{"id": "displayName", "value": "Сохранена"}, {"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "custom.width", "value": SEEN_WIDTH}]},
                    {"matcher": {"id": "byName", "options": "published"},
                     "properties": [{"id": "displayName", "value": "Опубликована"}, {"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "custom.width", "value": fit(102, filterable=True)}]},
                    {"matcher": {"id": "byName", "options": "usd"},
                     "properties": [{"id": "displayName", "value": "$ (в час — до)"}, {"id": "unit", "value": "currencyUSD"}, {"id": "custom.width", "value": fit(102, filterable=True)},
                                    {"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}},
                                    {"id": "max", "value": 2000}, {"id": "min", "value": 0},
                                    {"id": "color", "value": {"mode": "continuous-GrYlRd"}}]},
                    {"matcher": {"id": "byName", "options": "model"},
                     "properties": [{"id": "displayName", "value": "Оплата"}, {"id": "custom.width", "value": fit(74, filterable=True)},
                                    {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                    {"id": "mappings", "value": [{"type": "value", "options": {
                                        "fixed": {"text": "фикс", "color": "blue", "index": 0},
                                        "hourly": {"text": "почасовая", "color": "purple", "index": 1}}}]}]},
                    {"matcher": {"id": "byName", "options": "country"},
                     "properties": [{"id": "displayName", "value": "Страна"}, {"id": "custom.width", "value": fit(91, filterable=True)}]},
                    {"matcher": {"id": "byName", "options": "availability"},
                     "properties": [{"id": "displayName", "value": "Доступна"},
                                    {"id": "custom.width", "value": fit(66, filterable=True)},
                                    {"id": "mappings", "value": [{"type": "value", "options": {
                                        "available": {"text": "да", "index": 0},
                                        "no_longer_available": {"text": "снята", "index": 1},
                                        "private": {"text": "закрытая", "index": 2}}}]}]}],
                options={"showHeader": True, "cellHeight": "sm"}),
          17, 11, x=0)
    d.add(panel("piechart", "Upwork: тип оплаты",
                "Pie chart (кольцо) по всем вакансиям базы; легенда с процентами.",
                [target("A", ds("upwork"), UPWORK_MODEL_SQL, time_cols=())], ds("upwork"),
                defaults={"unit": "short"},
                overrides=[fixed_color("почасовая", "purple"), fixed_color("фикс", "blue"),
                           fixed_color("не указан", "#8e8e8e")],
                options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                         "pieType": "donut", "displayLabels": ["percent"],
                         "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"], "showLegend": True},
                         "tooltip": {"mode": "single"}}), 7, 11, x=17, newline=True)

    d.add(panel("geomap", "Upwork: страны заказчиков (последние 1000 вакансий)",
                "Geomap без интернета: контуры стран из комплекта Grafana, точки по названию страны "
                "через встроенный справочник (gazetteer). Размер и цвет — число вакансий.",
                [target("A", ds("upwork"), UPWORK_COUNTRY_SQL, time_cols=())], ds("upwork"),
                defaults={"color": {"mode": "continuous-YlRd"}, "unit": "short"},
                options={"view": {"id": "coords", "lat": 25, "lon": 10, "zoom": 1.4, "allLayers": True},
                         "controls": {"showZoom": True, "mouseWheelZoom": True, "showAttribution": False,
                                      "showScale": False, "showMeasure": False, "showDebug": False},
                         "basemap": {"type": "geojson", "name": "Страны", "config": {
                             "src": "public/maps/countries.geojson", "rules": [],
                             "style": {"color": {"fixed": "#3d4a5c"}, "opacity": 0.6,
                                       "lineWidth": 1, "symbol": {"fixed": "", "mode": "fixed"}}}},
                         "layers": [{"type": "markers", "name": "Вакансии", "tooltip": True,
                                     "location": {"mode": "lookup", "lookup": "country",
                                                  "gazetteer": "public/gazetteer/countries.json"},
                                     "config": {"showLegend": True,
                                                "style": {"size": {"field": "jobs", "min": 4, "max": 30, "fixed": 5},
                                                          "color": {"field": "jobs"}, "opacity": 0.75,
                                                          "symbol": {"mode": "fixed", "fixed": "img/icons/marker/circle.svg"},
                                                          "text": {"field": "jobs", "mode": "field", "fixed": ""},
                                                          "textConfig": {"fontSize": 9, "offsetY": -12, "textAlign": "center",
                                                                         "textBaseline": "bottom"}}}}],
                         "tooltip": {"mode": "details"}}), 12, 12, x=0)
    d.add(panel("histogram", "Upwork: бюджеты фиксированных вакансий",
                "Histogram: распределение бюджетов до $3000 корзинами по $100.",
                [target("A", ds("upwork"), UPWORK_BUDGET_SQL, time_cols=())], ds("upwork"),
                defaults={"unit": "currencyUSD", "color": {"mode": "fixed", "fixedColor": "orange"},
                          "custom": {"fillOpacity": 70, "lineWidth": 1}},
                options={"bucketSize": 100, "bucketOffset": 0, "combine": False,
                         "legend": {"showLegend": False, "displayMode": "list", "placement": "bottom"}}),
          12, 12, x=12, newline=True)

    d.add(panel("table", "Freelancehunt: последние проекты",
                "Подзапросы считают ставки проекта и находят заказчика; ссылка ведёт на проект.",
                [target("A", ds("freelancehunt"), FH_PROJECTS_SQL, time_cols=("seen",))], ds("freelancehunt"),
                defaults={"custom": {"filterable": True, "align": "auto", "cellOptions": {"type": "auto"}}},
                overrides=[
                    {"matcher": {"id": "byName", "options": "title"},
                     "properties": [{"id": "displayName", "value": "Проект"}, {"id": "custom.minWidth", "value": 120},
                                    {"id": "links", "value": [{"title": "Открыть на Freelancehunt",
                                                               "url": "${__data.fields.url}", "targetBlank": True}]}]},
                    {"matcher": {"id": "byName", "options": "url"}, "properties": [{"id": "custom.hidden", "value": True}]},
                    {"matcher": {"id": "byName", "options": "seen"},
                     "properties": [{"id": "displayName", "value": "Сохранён"}, {"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "custom.width", "value": SEEN_WIDTH}]},
                    {"matcher": {"id": "byName", "options": "bids"},
                     "properties": [{"id": "displayName", "value": "Ставок"}, {"id": "custom.width", "value": fit(50, filterable=True)},
                                    {"id": "custom.cellOptions", "value": {"type": "color-text"}},  # contrast, as «Сбор»
                                    {"id": "color", "value": {"mode": "thresholds"}},
                                    {"id": "thresholds", "value": thresholds("text", 1, "green", 10, "orange", 20, "red")}]},
                    {"matcher": {"id": "byName", "options": "budget"}, "properties": [{"id": "displayName", "value": "Бюджет"}, {"id": "custom.width", "value": fit(85, filterable=True)}]},
                    {"matcher": {"id": "byName", "options": "employer"}, "properties": [{"id": "displayName", "value": "Заказчик"}, {"id": "custom.width", "value": fit(100, filterable=True)}]}],
                options={"showHeader": True, "cellHeight": "sm"}), 14, 10, x=0)
    d.add(panel("bargauge", "Freelancehunt: кто чаще ставит",
                "Bar gauge: фрилансеры с наибольшим числом сохранённых ставок, топ-15 (по индексу bid_version_freelancer).",
                [target("A", ds("freelancehunt"), FH_BIDDERS_SQL, time_cols=())], ds("freelancehunt"),
                defaults={"unit": "short", "min": 0, "color": {"mode": "continuous-BlYlRd"}},
                options=bar_gauge_options("basic", values=True)), 10, 10, x=14, newline=True)

    d.add(panel("table", "Fiverr: последние гиги",
                "Таблица с подзапросами: категория по справочнику и число сохранённых отзывов гига.",
                [target("A", ds("fiverr"), FIVERR_GIGS_SQL, time_cols=("seen",))], ds("fiverr"),
                defaults={"custom": {"filterable": True, "align": "auto", "cellOptions": {"type": "auto"}}},
                overrides=[
                    {"matcher": {"id": "byName", "options": "title"},
                     "properties": [{"id": "displayName", "value": "Гиг"}, {"id": "custom.minWidth", "value": 120},
                                    {"id": "links", "value": [{"title": "Открыть на Fiverr", "url": "${__data.fields.url}",
                                                               "targetBlank": True}]}]},
                    {"matcher": {"id": "byName", "options": "url"}, "properties": [{"id": "custom.hidden", "value": True}]},
                    {"matcher": {"id": "byName", "options": "seen"},
                     "properties": [{"id": "displayName", "value": "Сохранён"}, {"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "custom.width", "value": SEEN_WIDTH}]},
                    {"matcher": {"id": "byName", "options": "seller"}, "properties": [{"id": "displayName", "value": "Продавец"}, {"id": "custom.width", "value": fit(90, filterable=True)}]},
                    {"matcher": {"id": "byName", "options": "category"}, "properties": [{"id": "displayName", "value": "Категория"}, {"id": "custom.width", "value": fit(110, filterable=True)}]},
                    {"matcher": {"id": "byName", "options": "reviews"},
                     "properties": [{"id": "displayName", "value": "Отзывов"}, {"id": "custom.width", "value": fit(60, filterable=True)},
                                    {"id": "custom.cellOptions", "value": {"type": "gauge", "mode": "lcd", "valueDisplayMode": "text"}},
                                    {"id": "min", "value": 0}, {"id": "max", "value": 20}]}],
                options={"showHeader": True, "cellHeight": "sm"}), 14, 10, x=0)
    d.add(panel("barchart", "Fiverr: гиги по категориям",
                "Bar chart, топ-15 категорий; подписи значений на столбцах.",
                [target("A", ds("fiverr"), FIVERR_CATEGORIES_SQL, time_cols=())], ds("fiverr"),
                defaults={"unit": "short", "color": {"mode": "fixed", "fixedColor": "green"},
                          "custom": {"fillOpacity": 70, "lineWidth": 1, "gradientMode": "hue"}},
                options={"orientation": "horizontal", "xField": "category", "showValue": "always",
                         "barWidth": 0.8, "groupWidth": 0.7, "stacking": "none", "xTickLabelMaxLength": 28,
                         "legend": {"showLegend": False, "displayMode": "list", "placement": "bottom"},
                         "tooltip": {"mode": "single"}}), 10, 10, x=14, newline=True)

    variables = []
    only = [journal_chart["id"]]
    annotations = [annotation(f"Простои: {p['title']}", ds(p["id"]), gaps_sql(p), COLORS[p["id"]], panels=only)
                   for p in ACTIVE]
    return dashboard("collection", "Сбор", "Идёт ли сбор и правильно ли он идёт: правила бывшей сводки :8883, "
                     "алерты и разрезы баз (D-032, D-034).",
                     d, variables, annotations, "12h", LINKS, period=True,
                     refresh="10s")  # one refresh 3-5 s (D-060)


def rule(uid, title, datasource_uid, sql, above, summary, description, chart, labels=None, paused=False):
    """One Grafana-managed rule: query A, threshold B (A > above). A query returning a `platform`
    column and one number gives one alert instance per platform."""
    return {
        "uid": uid, "title": title, "condition": "B",
        "data": [
            {"refId": "A", "datasourceUid": datasource_uid, "relativeTimeRange": {"from": WINDOW, "to": 0},
             "model": {"refId": "A", "datasource": ds(datasource_uid), "queryText": sql, "rawQueryText": sql,
                       "queryType": "table", "timeColumns": []}},
            {"refId": "B", "datasourceUid": "__expr__", "relativeTimeRange": {"from": 0, "to": 0},
             "model": {"refId": "B", "type": "threshold", "expression": "A", "datasource": EXPR,
                       "conditions": [{"evaluator": {"type": "gt", "params": [above]}}]}},
        ],
        "noDataState": "OK", "execErrState": "Error", "for": "0s", "isPaused": paused,
        "annotations": {"summary": summary, "description": description,
                        "__dashboardUid__": "collection", "__panelId__": str(chart)},
        "labels": {"monitor": "collection", **(labels or {})},
    }


# D-049 paused the rules while the collectors' databases were being replaced; the developers sent the paths
# of the relational layout on 07.12.2026 and the rules run again (D-050). A source listed here keeps its rule paused.
PAUSED_SOURCES = set(PAUSED)  # a collector stopped on purpose is not an alert (D-075)

# Rules of the removed event bus (D-042): provisioning keeps a rule until it is deleted by uid.
REMOVED_RULES = ("collector-tasks", "collector-captcha", "collector-gateway", "collector-incidents",
                 "collector-silent", "collector-fatal")


def alert_rules(collection):
    """The journal rules of the former :8883 (platforms.py) as Grafana-managed rules (D-034),
    evaluated every minute. "≥" of the :8883 rules is "> threshold - ε" here. Rules link to the journal
    chart, so state changes show there as annotations. No contact points or notification policies are
    provisioned and SMTP is off: nothing leaves the PC. The collectors' telemetry rules read the event
    bus and were removed with it (D-042).
    """
    chart = next(p["id"] for p in collection["panels"] if p["title"] == "Записи журнала по 10 минут")
    eps = 0.001
    rules = []
    for p in PLATFORMS:
        rules.append(rule(
            f"stall-{p['id']}", f"{p['title']}: нет записей журнала {STALL_MINUTES} минут", p["id"],
            minutes_since_sql(p), STALL_MINUTES - eps,
            f"{p['title']}: сбор стоит — в базе нет новых записей журнала {STALL_MINUTES} минут и дольше",
            "Минут с последней записи: {{ $values.A }}", chart, {"platform": p["id"], "source": "databases"},
            paused=p["id"] in PAUSED_SOURCES))
    return {"apiVersion": 1,
            "groups": [{"orgId": 1, "name": "Сбор: базы", "folder": "Мониторы", "interval": "1m", "rules": rules}],
            "deleteRules": [{"orgId": 1, "uid": uid} for uid in REMOVED_RULES]}
