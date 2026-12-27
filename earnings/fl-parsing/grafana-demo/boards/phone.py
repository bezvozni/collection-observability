"""The phone pages (D-072): «Главное», a page per platform and Google Trends, for a narrow upright screen.

Grafana puts the panels of any page into one column below 769 px but keeps their PC order, heights and column
widths. These pages are built for that column: every panel is full width, a table has at most four columns that
fit WIDTH and wraps its long text, legends sit under the chart. No live scheme and no introduction: the link «ПК»
opens the full page. The queries are those of the PC pages, so both show the same numbers."""

from boards import collectors, fiverr, freelancehunt, trends, upwork
from boards.collection import db_verdict_sql
from boards.grafana import (CLOCK_PX, LOKI, MIXED, PROMETHEUS, TIME_PX, Board, dashboard, ds, fit, fixed_color, named, panel,
                            target, value_colors)
from boards.nav import phone_links
from boards.otel import instant, kinded, logs_panel, series, service
from boards.platforms import COLORS, PLATFORMS, STALL_MINUTES
from boards.sql import NOW, duration_sql, rowid_first
from boards.trends_map import TRENDS

WIDTH = 310  # px inside a table panel on a 360 px screen (measured), the narrowest phone the pages are made for
RANGE = "6h"
ORDER = ("upwork", "freelancehunt", "fiverr")  # the owner, 27.12.2026: Upwork and FH first, Fiverr last
FRESH = {"upwork": ("Новые заказы", upwork.NEW_JOBS_SQL, "Заказ", "Оплата", fit(89)),
         "freelancehunt": ("Новые проекты", freelancehunt.NEW_PROJECTS_SQL, "Проект", "Бюджет", fit(85)),
         "fiverr": ("Новые гиги", fiverr.NEW_GIGS_SQL, "Гиг", "Цена", fit(51))}
BY_ID = {p["id"]: p for p in PLATFORMS}

LEGEND = {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
          "tooltip": {"mode": "multi", "sort": "desc"}}
LINE = {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": True}
WRAPPED = ("custom.cellOptions", {"type": "auto", "wrapText": True})
SOLVES = collectors.SOLVES


# A long word is cut at the column's edge: a cell wraps only between words. Grafana sets the height of a row by
# the spaces of the raw value, so spaces put in by a value mapping or an invisible break leave the row too low
# (tried, D-072). The queries put them in.
def worded(expr, label):
    """PromQL: the label in words, external_bridge_unavailable -> external bridge unavailable. label_replace
    replaces once, so a step for each of the first six _."""
    for _ in range(6):
        expr = f'label_replace({expr}, "{label}", "$1 $2", "{label}", "([^_]+)_(.+)")'
    return f'label_replace({expr}, "{label}", "$1: $2", "{label}", "([^:]+):([^ ].*)")'


def worded_sql(column):
    """The same for a title: HTML/CSS/React and module_for_shop get spaces to wrap at."""
    return f"replace(replace(replace({column}, ' / ', '/'), '/', ' / '), '_', ' ')"


def when_sql(clock):
    """The time of a record in the PC's time zone: the clock for today, the date (14.12) for an older one, so that
    a feed that stopped does not look fresh."""
    return ("CASE WHEN date(time, 'unixepoch', 'localtime') = date('now', 'localtime') "
            f"THEN strftime('{clock}', time, 'unixepoch', 'localtime') "
            "ELSE strftime('%d.%m', time, 'unixepoch', 'localtime') END AS \"Когда\"")


def table(title, description, targets, datasource, overrides, **extra):
    return panel("table", title, description, targets, datasource,
                 defaults={"custom": {"align": "left", "cellOptions": {"type": "auto"}, "minWidth": 40}},
                 overrides=overrides, options={"showHeader": True, "cellHeight": "sm"}, **extra)


def trends_verdict_sql(ord_):
    """The row of Google Trends in «Идёт ли сбор», in the columns of db_verdict_sql: an answer of Google is a
    record, and collection stands by the same threshold as on the platforms."""
    return (f"WITH k(now) AS (SELECT {NOW}), l(t) AS (SELECT (SELECT fetched FROM batch ORDER BY id DESC LIMIT 1))\n"
            f"SELECT {ord_} AS ord, 'Trends' AS \"Площадка\",\n"
            f"  CASE WHEN l.t IS NULL THEN 'нет данных' WHEN k.now - l.t >= {STALL_MINUTES * 60} THEN 'стоит' "
            f"ELSE 'идёт' END AS \"Сбор\",\n"
            f"  {duration_sql('max(0, k.now - l.t)')} AS \"Последняя запись\",\n"
            f"  (SELECT count(*) FROM batch WHERE id >= {rowid_first('batch', 'fetched', f'{NOW} - 3600')} "
            f"AND fetched >= {NOW} - 3600) AS \"Записей за час\", 'm-trends' AS page\nFROM k, l")


AGO = duration_sql('CAST("Последняя запись" * 60 AS INTEGER)')


def verdict_targets():
    out = []
    for i, uid in enumerate(ORDER):
        sql = (f"SELECT ord, \"Площадка\", \"Сбор\", {AGO} AS \"Последняя запись\", \"Записей за час\", 'm-{uid}' AS page\n"
               f"FROM ({db_verdict_sql(BY_ID[uid], i * 2)})")
        out.append(target(chr(65 + i), ds(uid), sql, time_cols=()))
    out.append(target("D", TRENDS, trends_verdict_sql(3), time_cols=()))  # after FH (2), before Fiverr (4)
    return out


def verdict_panel():
    return table(
        "Идёт ли сбор",
        f"По базам сборщиков: «стоит» — новых записей нет {STALL_MINUTES} минут и дольше. «Последняя» — сколько "
        "назад была запись. Название открывает страницу площадки. Ошибок сборщика вердикт не видит: они на "
        "странице площадки.",
        verdict_targets(), MIXED,
        [named("Площадка", ("links", [{"title": "Открыть", "url": "/d/${__data.fields.page}?kiosk"}])),
         named("Сбор", ("custom.width", fit(42)), ("custom.cellOptions", {"type": "color-text", "wrapText": True}),
               ("mappings", value_colors({"идёт": "green", "стоит": "red", "нет данных": "#8e8e8e"}))),
         named("Последняя запись", ("displayName", "Последняя"), ("custom.width", fit(77)), WRAPPED),
         named("Записей за час", ("displayName", "За час"), ("custom.width", fit(46)), ("unit", "locale")),
         named("page", ("custom.hidden", True))],
        transformations=[{"id": "merge", "options": {}},
                         {"id": "sortBy", "options": {"sort": [{"field": "ord"}]}},
                         {"id": "organize", "options": {"excludeByName": {"ord": True}}}])


def fresh_sql(uid, limit):
    """The fresh items of a platform page, cut to what fits a phone: when, what (a link), for how much."""
    _, sql, name, money, _ = FRESH[uid]
    what = worded_sql(f'"{name}"')
    return f'SELECT time, {when_sql("%H:%M")}, {what} AS "Что", "{money}" AS "Сколько", url FROM (\n{sql}\n) LIMIT {limit}'


def fresh_panel(title, description, uids, limit):
    targets = [target(chr(65 + i), ds(uid), fresh_sql(uid, limit)) for i, uid in enumerate(uids)]
    name, money = (FRESH[uids[0]][2:4] if len(uids) == 1 else ("Заказ", "Оплата"))
    return table(
        title, description + " Название открывает страницу на площадке.", targets, MIXED if len(uids) > 1 else ds(uids[0]),
        [named("time", ("custom.hidden", True)), named("Когда", ("custom.width", fit(CLOCK_PX))),
         named("Что", ("displayName", name), WRAPPED,
               ("links", [{"title": "Открыть", "url": "${__data.fields.url}", "targetBlank": True}])),
         named("Сколько", ("displayName", money), ("custom.width", max(FRESH[uid][4] for uid in uids))),
         named("url", ("custom.hidden", True))],
        **({"transformations": [{"id": "merge", "options": {}},
                                {"id": "sortBy", "options": {"sort": [{"field": "time", "desc": True}]}}]}
           if len(uids) > 1 else {}))


def pages_series():
    """Pages a minute of the three collectors on one chart: a dip shows who stopped."""
    names = [(BY_ID[uid]["title"], uid) for uid in ORDER]
    return panel(
        "timeseries", "Страниц в минуту",
        "Сколько страниц в минуту сборщик довёл до конца с новым или прежним содержимым; повторы и отложенные не "
        "считаются. Линия на нуле — сборщик ничего не собирает.",
        [series(chr(65 + i), f'sum(rate(parser_tasks_total{{job="coding-agents/{service(BY_ID[uid])}", '
                             'parser_outcome=~"done|unchanged"}[$__rate_interval])) * 60', title)
         for i, (title, uid) in enumerate(names)], PROMETHEUS,
        interval="5m",
        defaults={"unit": "none", "decimals": 1, "min": 0, "custom": LINE},
        overrides=[fixed_color(title, COLORS[uid]) for title, uid in names], options=LEGEND)


def solves_series(site=None):
    where = f'gateway_site="{site}", ' if site else ""
    return panel(
        "timeseries", "Капчи: решено и не удалось",
        "Сколько капч шлюз решил и не смог решить за каждые 15 минут"
        + (" для этой площадки" if site else " для всех площадок") + ". Много красного при малом зелёном — сбор "
        "стоит на капчах.",
        [series(ref, f'sum(increase({SOLVES}{{{where}gateway_outcome="{outcome}"}}[15m]))', name)
         for ref, outcome, name in (("A", "done", "решено"), ("B", "failed", "не удалось"))], PROMETHEUS, interval="15m",
        defaults={"unit": "none", "decimals": 0, "min": 0,
                  "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 70, "showPoints": "never",
                             "stacking": {"mode": "normal", "group": "A"}}},
        overrides=[fixed_color("решено", "green"), fixed_color("не удалось", "red")], options=LEGEND)


def solves_table(site):
    """Why the solves failed, most frequent first."""
    expr = (f'topk(8, sum by (gateway_solver, error_type) (round(increase({SOLVES}{{gateway_site="{site}", '
            'gateway_outcome="failed"}[$__range]))) > 0)')
    return counted_table(
        "Почему капчи не решаются",
        "Причины неудач за выбранный период, частые сверху. external_bridge_unavailable — у шлюза нет туннеля для "
        "браузера решателя; другие причины — отказы самого сервиса.",
        expr, {"error_type": "Причина", "gateway_solver": "Сервис"}, 96)


def failures_table(p):
    expr = kinded(f'topk(8, sum by (parser_task_kind, error_type) (round(increase(parser_tasks_total{{'
                  f'job="coding-agents/{service(p)}", parser_outcome=~"retry|failed", error_type!=""}}[$__range]))) > 0)')
    return counted_table(
        "Почему страницы не собрались",
        "Страницы, которые ушли на повтор или брошены за выбранный период, частые причины сверху. Число — ответ "
        "сайта; request_failed — запрос через шлюз не прошёл; attempts_exhausted — шлюз исчерпал попытки.",
        expr, {"error_type": "Причина", "Вид": "Вид"}, 96)


def counted_table(title, description, expr, columns, second_px):
    first, second = columns.values()
    return table(
        title, description, [instant("A", worded(expr, "error_type"))], PROMETHEUS,
        [named(first, WRAPPED), named(second, ("custom.width", second_px), WRAPPED),
         named("Раз", ("custom.width", fit(41)), ("decimals", 0)),
         {"matcher": {"id": "byName", "options": "parser_task_kind"}, "properties": [{"id": "custom.hidden", "value": True}]}],
        transformations=[
            {"id": "organize", "options": {
                "excludeByName": {"Time": True, "parser_task_kind": True},
                "indexByName": {**{name: i for i, name in enumerate(columns)}, "Value": 9},
                "renameByName": {**columns, "Value": "Раз"}}},
            {"id": "sortBy", "options": {"sort": [{"field": "Раз", "desc": True}]}}])


def outcome_series(p):
    """Pages by outcome, as on the collector's PC page, with the legend under the chart."""
    out = collectors.outcome_series(p)
    out["title"], out["options"], out["interval"] = "Страниц в минуту по исходам", LEGEND, "5m"
    return out


def counts(p):
    """The counts of the collector's PC page without the two that a phone has no room for."""
    out = collectors.collector_counts(p)
    out["targets"] = [t for t in out["targets"] if t["legendFormat"] not in ("снята", "страница p95")]
    out["description"] = (
        "Сколько страниц собрал сборщик за выбранный период и чем они кончились: новое; без изменений; повтор — "
        "сбой, сборщик повторит; брошена — попытки кончились; отложена — ждёт шлюз, это не сбой. Записей — сколько "
        "легло в базу. Можно собрать — сколько страниц очереди готово прямо сейчас.")
    out["title"] = f"{p['title']}: за период"
    out["options"]["orientation"] = "auto"
    return out


def log(p):
    """The collector's log of a day in a Logs panel: unlike a table it wraps a long address anywhere."""
    table_ = logs_panel(p)
    return panel("logs", "Важное за сутки", table_["description"], table_["targets"], LOKI,
                 options={"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "dedupStrategy": "none",
                          "showLabels": False, "showCommonLabels": False, "enableLogDetails": False,
                          "prettifyLogMessage": False, "enableInfiniteScrolling": False, "showControls": False,
                          "fontSize": "small", "syntaxHighlighting": False},
                 timeFrom=table_["timeFrom"], hideTimeOverride=True)


def add(d, item, h):
    d.add(item, 24, h, newline=True)


def now_page():
    d = Board()
    add(d, verdict_panel(), 7)
    add(d, solves_series(), 6)
    add(d, pages_series(), 7)
    add(d, fresh_panel("Свежие заказы", "Последние заказы Upwork и проекты Freelancehunt вместе, новые сверху.",
                       ("upwork", "freelancehunt"), 8), 14)
    return dashboard("m-now", "Главное", "Телефон: идёт ли сбор, капчи и свежие заказы (D-072).", d, [], [], RANGE,
                     phone_links("m-now"), period=True, refresh="10s")


def platform_page(p):
    uid = p["id"]
    title = FRESH[uid][0]
    d = Board()
    add(d, counts(p), 6)
    add(d, fresh_panel(title, f"{title}, которые сборщик нашёл последними, свежие сверху.", (uid,), 10), 12)
    add(d, outcome_series(p), 7)
    add(d, solves_series(uid), 6)
    add(d, solves_table(uid), 7)
    add(d, failures_table(p), 8)
    add(d, log(p), 8)
    return dashboard(f"m-{uid}", p["title"], f"Телефон: сбор {p['title']} за выбранный период (D-072).", d, [], [],
                     RANGE, phone_links(f"m-{uid}"), period=True,
                     refresh="30s" if uid == "fiverr" else "10s")


TRENDS_STATE_SQL = f"""WITH f AS MATERIALIZED (SELECT * FROM (
{trends.FLOW_SQL}
))
SELECT 1 AS ord, 'Шлюз' AS "Что", gateway AS "Сейчас", gateway_note AS "Подробно" FROM f
UNION ALL SELECT 2, 'Ответы', fetched, trends_note FROM f
UNION ALL SELECT 3, 'Очередь', pending, queue_note FROM f
UNION ALL SELECT 4, 'Новое', added, added_note FROM f
ORDER BY ord"""


def trends_page():
    d = Board()
    add(d, table(
        "Google Trends: что сейчас",
        "Шлюз «на паузе» — сборщик сам ждёт, причина рядом. «Ответы» и «Новое» — за последний час.",
        [target("A", TRENDS, TRENDS_STATE_SQL, time_cols=())], TRENDS,
        [named("ord", ("custom.hidden", True)), named("Что", ("custom.width", fit(62))),
         named("Сейчас", ("custom.width", fit(70)), ("custom.cellOptions", {"type": "color-text"}),
               ("color", {"mode": "fixed", "fixedColor": "text"}), ("mappings", value_colors({"работает": "green", "на паузе": "orange", "техпауза": "orange"}))),
         named("Подробно", WRAPPED)]), 12)
    add(d, panel(
        "timeseries", "Записей за каждые 5 минут",
        "Ответы Google и новые фразы за каждые 5 минут выбранного периода. Провал до нуля — сбор стоял.",
        [target("A", TRENDS, trends.RHYTHM_SQL)], TRENDS,
        defaults={"unit": "short", "min": 0, "decimals": 0, "custom": LINE},
        overrides=[fixed_color("Интерес за год", "green"), fixed_color("С чем ещё ищут", "yellow"),
                   fixed_color("Новые фразы", "blue")], options=LEGEND), 7)
    add(d, panel(
        "bargauge", "Через какие сети шли ответы",
        "Сколько ответов Google пришло через каждую сеть шлюза за выбранный период.",
        [target("A", TRENDS, trends.EXIT_SHARE_SQL, time_cols=())], TRENDS,
        defaults={"unit": "short", "min": 0, "color": {"mode": "fixed", "fixedColor": "purple"}},
        options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True, "valueMode": "color",
                 "namePlacement": "left", "sizing": "auto", "text": {"titleSize": 13, "valueSize": 16},
                 "reduceOptions": {"values": True, "calcs": [], "fields": "/^Ответов$/"}}), 7)
    add(d, table(
        "Что записано последним",
        "Последние записи сборщика, свежие сверху: что Google ответил и про какую фразу.",
        [target("A", TRENDS, f'SELECT time, {when_sql("%H:%M:%S")}, "Событие", "Фраза" FROM (\n{trends.FEED_SQL}\n) LIMIT 15')], TRENDS,
        [named("time", ("custom.hidden", True)), named("Когда", ("custom.width", fit(TIME_PX))),
         named("Событие", ("custom.width", fit(110)), ("custom.cellOptions", {"type": "color-text"}),
               ("mappings", value_colors({"интерес за год": "green", "общий вес": "purple", "с чем ещё ищут": "yellow",
                                          "новые фразы": "blue"}))),
         named("Фраза", WRAPPED)]), 14)
    return dashboard("m-trends", "Google Trends", "Телефон: сбор Google Trends (D-072).", d, [], [], RANGE,
                     phone_links("m-trends"), period=True, refresh="10s")
