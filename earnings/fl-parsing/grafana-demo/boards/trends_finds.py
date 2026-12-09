"""«Находки Trends» (D-052): the phrase of the day and what else the map found, new every day."""

from boards.grafana import Board, dashboard, panel, target, value_colors, width
from boards.nav import LINKS
from boards.trends_map import (CLOSENESS, MONTHS_FULL, TABLE_DEFAULTS, TABLE_OPTIONS, TRENDS, closeness_sql, daily,
                               month_sql, sparkline_table, tier_sql)


LATEST_CURVES_SQL = """SELECT CAST(strftime('%s', s.date) AS INTEGER) AS time, b.term AS term, s.value AS "Интерес"
FROM series s JOIN batch b ON b.id = s.batch_id
WHERE b.id > (SELECT max(id) FROM batch) - 4 ORDER BY b.id, s.date"""
LATEST_RELATED_SQL = """WITH last AS (SELECT r.id, r.parent FROM related_response r
  WHERE EXISTS (SELECT 1 FROM related_edge e WHERE e.response_id = r.id) ORDER BY r.id DESC LIMIT 3)
SELECT l.parent AS "Для фразы", CASE e.kind WHEN 'trends_top' THEN 'чаще всего' WHEN 'trends_rising' THEN 'растут'
  ELSE e.kind END AS "Список", e.rank AS "Место", e.child AS "С чем ещё ищут",
  CASE e.formatted WHEN 'Breakout' THEN 'взлёт' ELSE e.formatted END AS "Доля или рост"
FROM last l JOIN related_edge e ON e.response_id = l.id ORDER BY l.id DESC, e.kind DESC, e.rank LIMIT 40"""

# Finds of the day. The phrase of the day is a hidden variable: one query, every panel of it reads it. It is
# a measured phrase with a clear curve (a week of 20 or more) and Google's neighbours, when there is one.
LAST_BATCH = "last AS (SELECT term, max(id) AS id FROM batch GROUP BY term)"
DAY_KEY = "(SELECT rowid FROM query WHERE term = l.term)"
PHRASE_SQL = f"""WITH {LAST_BATCH}
SELECT l.term FROM last l
ORDER BY (SELECT max(value) FROM series WHERE batch_id = l.id) >= 20
  AND EXISTS (SELECT 1 FROM related_response r WHERE r.parent = l.term
    AND EXISTS (SELECT 1 FROM related_edge e WHERE e.response_id = r.id)) DESC, {daily(DAY_KEY)}
LIMIT 1"""
PHRASE = "${phrase:sqlstring}"
CURVE_SQL = f"""SELECT CAST(strftime('%s', date) AS INTEGER) AS time, value AS "Интерес" FROM series
WHERE batch_id = (SELECT max(id) FROM batch WHERE term = {PHRASE}) ORDER BY date"""
FACTS_SQL = f"""WITH b AS (SELECT max(id) AS id FROM batch WHERE term = {PHRASE}),
pk AS (SELECT s.date, s.value FROM series s, b WHERE s.batch_id = b.id ORDER BY s.value DESC, s.date DESC LIMIT 1),
nw AS (SELECT s.value FROM series s, b WHERE s.batch_id = b.id AND s.partial = 0 ORDER BY s.date DESC LIMIT 1)
SELECT {month_sql('pk.date', MONTHS_FULL)} || ' ' || strftime('%Y', pk.date) AS "Пик года",
  nw.value / max(pk.value, 1) AS "Сейчас от пика",
  {closeness_sql(PHRASE)} AS "Близость к теме",
  (SELECT count(*) FROM edge WHERE child = {PHRASE}) AS "Ведут к ней"
FROM pk, nw"""
PATH_SQL = f"""WITH RECURSIVE up(term, parent, depth) AS (SELECT term, parent, depth FROM query WHERE term = {PHRASE}
  UNION ALL SELECT q.term, q.parent, q.depth FROM query q JOIN up ON q.term = up.parent)
SELECT depth AS "Шаг", term AS "Фраза" FROM up ORDER BY depth"""
RELATED_SQL = f"""WITH r AS (SELECT r.id FROM related_response r WHERE r.parent = {PHRASE}
  AND EXISTS (SELECT 1 FROM related_edge e WHERE e.response_id = r.id) ORDER BY r.id DESC LIMIT 1)
SELECT CASE e.kind WHEN 'trends_top' THEN 'чаще всего' WHEN 'trends_rising' THEN 'растут' ELSE e.kind END AS "Список",
  e.child AS "С чем её ищут", CASE e.formatted WHEN 'Breakout' THEN 'взлёт' ELSE e.formatted END AS "Доля или рост"
FROM r JOIN related_edge e ON e.response_id = r.id ORDER BY e.kind DESC, e.rank"""
MORE_SQL = f"""WITH {LAST_BATCH},
pick AS (SELECT l.term, l.id FROM last l WHERE l.term <> {PHRASE}
  AND (SELECT max(value) FROM series WHERE batch_id = l.id) >= 10 ORDER BY {daily(DAY_KEY)} LIMIT 8)
SELECT CAST(strftime('%s', s.date) AS INTEGER) AS time, p.term AS term, s.value AS "Интерес"
FROM pick p JOIN series s ON s.batch_id = p.id ORDER BY p.term, s.date"""


def change_sql(order):
    """The 8 phrases whose last 9 weeks differ most from the first 9 weeks of the year: their weekly
    series with the change as a second label. Phrases whose best week is under 10 are noise and skipped."""
    ratio = "(g.late + 1) / (g.early + 1)"
    change = (f"CASE WHEN {ratio} >= 1 THEN 'выше в ' || replace(printf('%.1f', {ratio}), '.', ',') || ' раза' "
              f"ELSE 'ниже в ' || replace(printf('%.1f', 1 / ({ratio})), '.', ',') || ' раза' END")
    return f"""WITH {LAST_BATCH},
e AS (SELECT l.term, l.id, min(s.date) AS a, max(s.date) AS z, max(s.value) AS top
  FROM last l JOIN series s ON s.batch_id = l.id AND s.partial = 0 GROUP BY l.id),
g AS (SELECT e.term, e.id, avg(CASE WHEN s.date > date(e.z, '-63 days') THEN s.value END) AS late,
  avg(CASE WHEN s.date < date(e.a, '+63 days') THEN s.value END) AS early
  FROM e JOIN series s ON s.batch_id = e.id AND s.partial = 0
  WHERE e.top >= 10 AND {tier_sql('e.term')} <> 'в стороне' GROUP BY e.id),
pick AS (SELECT g.term, g.id, {ratio} AS r, {change} AS change FROM g ORDER BY {ratio} {order} LIMIT 8)
SELECT CAST(strftime('%s', s.date) AS INTEGER) AS time, p.term AS term, p.change AS change, s.value AS "Интерес"
FROM pick p JOIN series s ON s.batch_id = p.id ORDER BY p.r {order}, s.date"""


PEAKS_SQL = f"""WITH RECURSIVE {LAST_BATCH},
r AS (SELECT s.date, row_number() OVER (PARTITION BY s.batch_id ORDER BY s.value DESC, s.date DESC) AS i
  FROM series s JOIN last l ON l.id = s.batch_id WHERE s.value > 0),
pk AS (SELECT strftime('%Y-%m', date) AS m, count(*) AS n FROM r WHERE i = 1 GROUP BY 1),
w AS (SELECT min(date) AS a, max(date) AS z FROM series WHERE batch_id = (SELECT max(id) FROM batch)),
mon(m) AS (SELECT strftime('%Y-%m', a) FROM w
  UNION ALL SELECT strftime('%Y-%m', date(m || '-01', '+1 month')) FROM mon, w WHERE m < strftime('%Y-%m', w.z))
SELECT {month_sql("m || '-01'")} || CASE WHEN m = (SELECT min(m) FROM mon) OR substr(m, 6) = '01'
    THEN ' ' || substr(m, 1, 4) ELSE '' END AS "Месяц", coalesce(pk.n, 0) AS "Фраз на пике"
FROM mon LEFT JOIN pk USING (m) ORDER BY m"""
BREAKOUTS_SQL = f"""SELECT * FROM (SELECT child AS "Взлетела", min(parent) AS "Рядом с фразой",
    count(DISTINCT parent) AS "У скольких фраз"
  FROM related_edge WHERE kind = 'trends_rising' AND formatted = 'Breakout'
  GROUP BY child ORDER BY {daily('min(rowid)')} LIMIT 12)
ORDER BY 3 DESC, 1"""
ODD_SQL = f"""SELECT * FROM (SELECT q.term AS "Фраза", q.parent AS "Пришла от",
    {closeness_sql('q.term')} AS "Близость к теме"
  FROM query q WHERE {tier_sql('q.term')} = 'в стороне' ORDER BY {daily('q.rowid')} LIMIT 12)
ORDER BY 3"""
WORDS_SQL = """WITH RECURSIVE w(rest, word) AS (SELECT term || ' ', '' FROM query
  UNION ALL SELECT substr(rest, instr(rest, ' ') + 1), substr(rest, 1, instr(rest, ' ') - 1) FROM w WHERE rest <> '')
SELECT word AS "Слово", count(*) AS "Фраз" FROM w
WHERE word NOT IN ('', 'a', 'an', 'and', 'are', 'be', 'can', 'do', 'for', 'i', 'in', 'is', 'it', 'me', 'my', 'of', 'on',
  'the', 'to', 'with', 'you')
GROUP BY word ORDER BY 2 DESC, 1 LIMIT 20"""
TOP_SQL = """SELECT term AS "Фраза", value AS "Во сколько раз чаще «vpn»" FROM weight
ORDER BY value DESC LIMIT 15"""


def page():
    d = Board()
    d.row("Фраза дня: ${phrase}")
    d.add(panel(
        "timeseries", "Как её искали весь год",
        "Недельный интерес к фразе дня в США за последние 12 месяцев: доля от самой частой недели в том же замере "
        "Google, а не число поисков. Фраза дня выбирается заново каждую полночь из уже измеренных.",
        [target("A", TRENDS, CURVE_SQL)], TRENDS,
        defaults={"min": 0, "unit": "none", "color": {"mode": "fixed", "fixedColor": "green"},
                  "custom": {"lineWidth": 2, "fillOpacity": 15, "showPoints": "never", "spanNulls": True,
                             "lineInterpolation": "smooth"}},
        options={"legend": {"showLegend": False}, "tooltip": {"mode": "single"}}), 12, 9)
    d.add(panel(
        "table", "С чем её ищут",
        "Последний непустой ответ Google «с чем ещё ищут» для фразы дня. «Чаще всего» — доля от самого частого "
        "соседа (100); «растут» — рост за год, «взлёт» — больше чем в 50 раз.",
        [target("A", TRENDS, RELATED_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS,
        overrides=[{"matcher": {"id": "byName", "options": "Список"},
                    "properties": [{"id": "custom.width", "value": 100},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "mappings", "value": value_colors({"чаще всего": "blue", "растут": "green"})}]},
                   width("Доля или рост", 116)],
        options=TABLE_OPTIONS), 7, 9, x=12)
    path = d.add(panel(
        "table", "Как к ней пришли",
        "Цепочка соседних запросов от начальной темы до фразы дня: от какой фразы Google привёл к следующей.",
        [target("A", TRENDS, PATH_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS, overrides=[width("Шаг", 48)], options=TABLE_OPTIONS), 5, 5, x=19)
    facts = d.add(panel(
        "stat", "В цифрах",
        "«Пик года» — месяц самой частой недели; «сейчас от пика» — последняя полная неделя от этой недели; "
        "«близость к теме» — насколько фраза по смыслу близка к начальной теме; «ведут к ней» — от скольких фраз "
        "карты Google привёл к этой.",
        [target("A", TRENDS, FACTS_SQL, time_cols=())], TRENDS,
        defaults={"color": {"mode": "fixed", "fixedColor": "text"}, "decimals": 0},
        overrides=[{"matcher": {"id": "byRegexp", "options": "/^(Сейчас от пика|Близость к теме)$/"},
                    "properties": [{"id": "unit", "value": "percentunit"}]}],
        options={"reduceOptions": {"values": False, "calcs": ["lastNotNull"], "fields": "/.*/"},
                 "orientation": "horizontal", "textMode": "value_and_name", "colorMode": "none", "graphMode": "none",
                 "justifyMode": "auto", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 12, "valueSize": 15}}), 5, 4, x=19, newline=True)
    facts["gridPos"]["y"] = path["gridPos"]["y"] + 5
    d.y = path["gridPos"]["y"] + 9

    d.row("Ещё находки дня")
    d.add(sparkline_table(
        "Ещё восемь фраз дня",
        "Случайные фразы карты, уже измеренные Google Trends: кривая — их недельный интерес за год. Подборка "
        "меняется каждую полночь.",
        MORE_SQL, {"term": "Фраза"}, "blue"), 12, 10)
    d.add(panel(
        "timeseries", "Что Google ответил последним: интерес за год",
        "Недельные ряды последних измеренных фраз. Это доля от самой частой недели в замере, а не число поисков: "
        "сравнивать фразы между собой по ней нельзя — для этого «общий вес».",
        [target("A", TRENDS, LATEST_CURVES_SQL)], TRENDS,
        defaults={"displayName": "${__field.labels.term}", "min": 0, "unit": "none",
                  "custom": {"lineWidth": 2, "fillOpacity": 8, "showPoints": "never", "spanNulls": True}},
        options={"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "multi", "sort": "desc"}},
        transformations=[{"id": "partitionByValues", "options": {"fields": ["term"], "keepFields": False}}]),
          12, 10, x=12, newline=True)
    change = ("Последние 9 недель года против первых 9 недель — по недельному интересу Google Trends. Берутся фразы "
              "по теме и ещё не оценённые; фразы, у которых даже самая частая неделя меньше 10, не берутся: у них "
              "слишком мало поисков.")
    d.add(sparkline_table("Растут сильнее всех за год", change, change_sql("DESC"),
                          {"term": "Фраза", "change": "Конец года к началу"}, "green"), 12, 10)
    d.add(sparkline_table("Остывают сильнее всех за год", change, change_sql("ASC"),
                          {"term": "Фраза", "change": "Конец года к началу"}, "orange"), 12, 10, x=12, newline=True)
    d.add(panel(
        "table", "Взлёты: соседи, выросшие больше чем в 50 раз",
        "Соседние запросы, которые Google Trends пометил «взлётом» — за год их искали больше чем в 50 раз чаще. "
        "Двенадцать случайных на сегодня; «у скольких фраз» — сколько фраз карты дали этот взлёт.",
        [target("A", TRENDS, BREAKOUTS_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS, overrides=[width("У скольких фраз", 132)], options=TABLE_OPTIONS), 12, 9)
    d.add(panel(
        "table", "С чем ещё ищут: последние непустые ответы",
        "Соседние запросы, которые Google Trends дал для последних фраз. «Чаще всего» — доля от самого частого "
        "соседа (100); «растут» — рост за год, «взлёт» — больше чем в 50 раз. Каждая новая из них встаёт в очередь.",
        [target("A", TRENDS, LATEST_RELATED_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS,
        overrides=[width("Место", 64),
                   *[{"matcher": {"id": "byName", "options": name},
                      "properties": [{"id": "custom.cellOptions", "value": {"type": "auto", "wrapText": True}}]}
                     for name in ("Для фразы", "С чем ещё ищут")],
                   {"matcher": {"id": "byName", "options": "Список"},
                    "properties": [{"id": "custom.width", "value": 100},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "mappings", "value": value_colors({"чаще всего": "blue", "растут": "green"})}]},
                   width("Доля или рост", 116)],
        options=TABLE_OPTIONS), 12, 9, x=12, newline=True)
    d.add(panel(
        "barchart", "Когда у фраз был пик года",
        "Сколько измеренных фраз искали чаще всего именно в этот месяц (по самой частой неделе каждой фразы).",
        [target("A", TRENDS, PEAKS_SQL, time_cols=())], TRENDS,
        defaults={"unit": "short", "min": 0, "color": {"mode": "fixed", "fixedColor": "purple"},
                  "custom": {"fillOpacity": 80, "lineWidth": 0}},
        options={"xField": "Месяц", "orientation": "vertical", "showValue": "auto", "groupWidth": 0.8,
                 "barWidth": 0.9, "xTickLabelSpacing": 0, "legend": {"showLegend": False},
                 "tooltip": {"mode": "single"}}), 12, 8)
    d.add(panel(
        "bargauge", "Что ищут чаще всего из измеренного",
        "Во сколько раз фразу ищут чаще, чем «vpn» (вес vpn = 1), — по общему весу из замеров Google Trends, "
        "США, последние 12 месяцев. Это сравнение, а не число поисков.",
        [target("A", TRENDS, TOP_SQL, time_cols=())], TRENDS,
        defaults={"unit": "suffix:×", "decimals": 1, "min": 0, "color": {"mode": "continuous-BlPu"}},
        options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True, "valueMode": "color",
                 "namePlacement": "left", "sizing": "auto",
                 "reduceOptions": {"values": True, "calcs": [], "fields": "/^Во сколько/"}}), 12, 8, x=12, newline=True)
    d.add(panel(
        "table", "Случайные попутчики: связаны, но не по теме",
        "Фразы, к которым Google привёл от фраз карты, но по смыслу они далеко от начальной темы. Двенадцать "
        "случайных на сегодня; «близость» — 100 % значит совпадает с темой.",
        [target("A", TRENDS, ODD_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS,
        overrides=[width("Близость к теме", 132, **CLOSENESS)],
        options=TABLE_OPTIONS), 12, 9)
    d.add(panel(
        "bargauge", "Из каких слов состоят фразы",
        "Двадцать самых частых слов во всех фразах карты запросов (без служебных: to, is, for, the…).",
        [target("A", TRENDS, WORDS_SQL, time_cols=())], TRENDS,
        defaults={"unit": "none", "decimals": 0, "min": 0, "color": {"mode": "fixed", "fixedColor": "green"}},
        options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True, "valueMode": "color",
                 "namePlacement": "left", "sizing": "auto",
                 "reduceOptions": {"values": True, "calcs": [], "fields": "/^Фраз$/"}}), 12, 9, x=12, newline=True)
    phrase = {"type": "query", "name": "phrase", "label": "Фраза дня", "datasource": TRENDS, "query": PHRASE_SQL,
              "definition": PHRASE_SQL, "refresh": 2, "sort": 0, "hide": 2, "multi": False,
              "includeAll": False}
    return dashboard("trends-finds", "Находки Trends",
                     "Каждый день новая подборка из карты запросов Google Trends: фраза дня, взлёты, что растёт и "
                     "остывает, случайные попутчики. Только чтение (D-052).",
                     d, [phrase], [], "380d", LINKS, refresh="5s")  # one refresh about 2 s
