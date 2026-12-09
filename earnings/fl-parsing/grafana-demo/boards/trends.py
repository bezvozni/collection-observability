"""«База Trends» (D-045): the Google Trends collector's database as its live process."""

from boards.canvas import FLOW_MUTED, STATE_COLORS, canvas_root, flow_arrow, flow_node, flow_text
from boards.grafana import Board, annotation, dashboard, fixed_color, panel, target, ts_options, value_colors
from boards.nav import LINKS
from boards.sql import FROM_S, K, NOW, TO_S, buckets, duration_sql, grouped, rowid_first
from boards.trends_map import TRENDS


FAMILY = ("CASE substr(provider, 1, instr(provider || '-', '-') - 1) WHEN 'tor' THEN 'Tor' "
          "WHEN 'psiphon' THEN 'Psiphon' WHEN 'opera' THEN 'Opera VPN' WHEN 'geph' THEN 'Geph' "
          "WHEN 'proton' THEN 'Proton VPN' WHEN 'hide' THEN 'hide.me' WHEN 'warp' THEN 'Cloudflare WARP' "
          "WHEN 'hola' THEN 'Hola' ELSE coalesce(provider, 'неизвестно') END")
FAMILY_COLORS = {"Tor": "purple", "Psiphon": "blue", "Opera VPN": "red", "Geph": "yellow", "Proton VPN": "green",
                 "hide.me": "orange", "Cloudflare WARP": "super-light-orange", "Hola": "light-blue"}
FLOW_STALL = 300  # seconds without a Google answer: the arrows of the scheme turn red
FLOW_SQL = f"""WITH k(now) AS (SELECT {NOW}),
q AS (SELECT count(*) AS total, sum(state = 'pending') AS pending, sum(state = 'done') AS done,
  sum(state = 'failed') AS failed, max(depth) AS depth FROM query),
a AS (SELECT count(*) AS n FROM query WHERE rowid > (SELECT max(rowid) FROM query) - 20000 AND added >= {K} - 3600),
b AS (SELECT count(*) AS n, count(DISTINCT provider) AS exits FROM batch
  WHERE id >= {rowid_first('batch', 'fetched', f'{K} - 3600')} AND fetched >= {K} - 3600),
l AS (SELECT provider, fetched FROM batch ORDER BY id DESC LIMIT 1),
w AS (SELECT count(*) AS n FROM weight WHERE measured >= {K} - 3600),
r AS (SELECT count(*) AS n FROM related_response
  WHERE id >= {rowid_first('related_response', 'fetched', f'{K} - 3600')} AND fetched >= {K} - 3600),
g AS (SELECT max(until) AS until FROM route_pause WHERE key = 'gateway'),
s AS (SELECT max(CASE WHEN key = 'gateway_pause_reason' THEN value END) AS reason,
  max(CASE WHEN key = 'maintenance_pause' THEN value END) AS maintenance
  FROM setting WHERE key IN ('gateway_pause_reason', 'maintenance_pause'))
SELECT
  (SELECT count(*) FROM branch_root) AS seeds,
  'напр. ' || (SELECT group_concat(term, ', ') FROM (SELECT term FROM branch_root ORDER BY length(term) LIMIT 3)) || '…' AS seeds_note,
  {grouped("q.pending")} AS pending,
  'ждут · готово ' || {grouped("q.done")} || ' · не удалось ' || {grouped("q.failed")} AS queue_note,
  CASE WHEN s.maintenance = '1' THEN 'техпауза' WHEN g.until > k.now THEN 'на паузе' ELSE 'работает' END AS gateway,
  CASE WHEN s.maintenance = '1' THEN 'сбор остановлен вручную'
    WHEN g.until > k.now THEN 'ещё ' || {duration_sql("g.until - k.now")} || ': ' || CASE s.reason
      WHEN 'gateway unavailable' THEN 'шлюз недоступен или занят' WHEN 'rate limited' THEN 'Google ограничил частоту'
      ELSE coalesce(s.reason, 'причина не записана') END
    ELSE 'выходов за час: ' || b.exits || ' · последний ' || coalesce(l.provider, '—') END AS gateway_note,
  {grouped("b.n")} AS fetched,
  CASE WHEN l.fetched IS NULL THEN 'ответов ещё не было'
    ELSE 'измерено за час · последний ответ ' || {duration_sql("k.now - l.fetched")} || ' назад' END AS trends_note,
  'рядов «интерес за год»: +' || {grouped("b.n")} AS answer_series,
  'замеров «общий вес»: +' || {grouped("w.n")} AS answer_weight,
  'ответов «с чем ещё ищут»: +' || {grouped("r.n")} AS answer_related,
  '+' || {grouped("a.n")} AS added,
  'за час · всего фраз ' || {grouped("q.total")} || ' · связей ' || {grouped("(SELECT count(*) FROM edge)")}
    || ' · шагов от начальных тем: до ' || q.depth AS added_note,
  CASE WHEN g.until > k.now OR s.maintenance = '1' THEN 'пауза' WHEN l.fetched IS NULL THEN 'нет данных'
    WHEN k.now - l.fetched <= {FLOW_STALL} THEN 'идёт' ELSE 'стоит' END AS flow
FROM k, q, a, b, w, r, g, s LEFT JOIN l ON 1"""
FEED_SQL = f"""WITH k(now) AS (SELECT {NOW}),
ev(at, what, term, via, detail) AS (
  SELECT * FROM (SELECT fetched, 'интерес за год', term, provider, 'недель: ' || rows FROM batch ORDER BY id DESC LIMIT 40)
  UNION ALL SELECT * FROM (SELECT r.fetched, 'с чем ещё ищут', r.parent, r.provider,
      CASE (SELECT count(*) FROM related_edge e WHERE e.response_id = r.id) WHEN 0 THEN 'Google ничего не предложил'
      ELSE 'соседних фраз: ' || (SELECT count(*) FROM related_edge e WHERE e.response_id = r.id) END
    FROM related_response r ORDER BY r.id DESC LIMIT 40)
  UNION ALL SELECT * FROM (SELECT measured, 'общий вес', term, '',
      'вес ' || printf('%.3g', value) || ' (vpn = 1), сравнили с «' || coalesce(anchor, '—') || '»'
    FROM weight ORDER BY rowid DESC LIMIT 40)
  UNION ALL SELECT * FROM (SELECT max(added), 'новые фразы', coalesce(parent, '(начальная тема)'), '',
      'в очередь: +' || count(*) || ', шаг ' || max(depth) || ', напр. «' || min(term) || '»'
    FROM (SELECT term, parent, depth, added FROM query ORDER BY rowid DESC LIMIT 400)
    GROUP BY parent, CAST(added AS INTEGER) ORDER BY 1 DESC LIMIT 20))
SELECT CAST(at AS INTEGER) AS time, {duration_sql("k.now - at")} AS "Назад", what AS "Событие", term AS "Фраза",
  via AS "Выход шлюза", detail AS "Подробно"
FROM ev, k ORDER BY at DESC LIMIT 60"""
RHYTHM_SQL = f"""WITH RECURSIVE {buckets(300)},
c AS (SELECT CAST(fetched AS INTEGER) / 300 * 300 AS time, count(*) AS n FROM batch
  WHERE id >= {rowid_first('batch', 'fetched', f'({FROM_S}/300)*300')} AND fetched >= ({FROM_S}/300)*300 GROUP BY 1),
r AS (SELECT CAST(fetched AS INTEGER) / 300 * 300 AS time, count(*) AS n FROM related_response
  WHERE id >= {rowid_first('related_response', 'fetched', f'({FROM_S}/300)*300')} AND fetched >= ({FROM_S}/300)*300 GROUP BY 1),
a AS (SELECT CAST(added AS INTEGER) / 300 * 300 AS time, count(*) AS n FROM query
  WHERE rowid >= {rowid_first('query', 'added', f'({FROM_S}/300)*300')} AND added >= ({FROM_S}/300)*300 GROUP BY 1)
SELECT b.time AS time, coalesce(c.n, 0) AS "Интерес за год", coalesce(r.n, 0) AS "С чем ещё ищут",
  coalesce(a.n, 0) AS "Новые фразы"
FROM b LEFT JOIN c USING(time) LEFT JOIN r USING(time) LEFT JOIN a USING(time) ORDER BY 1"""
PAUSES_SQL = f"""WITH s AS (SELECT CAST(fetched AS INTEGER) AS e FROM batch WHERE fetched >= {FROM_S} - 3600),
g AS (SELECT lag(e) OVER (ORDER BY e) AS a, e AS z FROM s)
SELECT a AS time, z AS timeEnd, 'Ответов Google не было ' || {duration_sql("z - a")} AS text FROM g
WHERE z - a >= {FLOW_STALL} AND z >= {FROM_S}
UNION ALL
SELECT max(e) AS time, {NOW} AS timeEnd, 'Ответов Google нет уже ' || {duration_sql(f"{NOW} - max(e)")} AS text FROM s
HAVING {NOW} - max(e) >= {FLOW_STALL}"""
EXITS_SQL = f"""WITH k(now) AS (SELECT {NOW}),
s AS (SELECT CAST(fetched AS INTEGER) AS t, {FAMILY} AS v,
  lead(CAST(fetched AS INTEGER)) OVER (ORDER BY id) AS nt FROM batch WHERE fetched >= {FROM_S} - 600)
SELECT t AS time, v AS "Выход шлюза" FROM s
UNION ALL SELECT t + 60, NULL FROM s, k WHERE nt - t > {FLOW_STALL} OR (nt IS NULL AND k.now - t > {FLOW_STALL})
ORDER BY 1"""
EXIT_SHARE_SQL = f"""SELECT {FAMILY} AS "Выход", count(*) AS "Ответов" FROM batch
WHERE fetched >= {FROM_S} AND fetched <= {TO_S} GROUP BY 1 ORDER BY 2 DESC"""
TABLES = [
    ("query", "фразы и их очередь: состояние, попытки, шаг от начальной темы"),
    ("edge", "связи «фраза → соседняя фраза» с датой находки"),
    ("batch", "ответы «интерес за год»: фраза, выход шлюза, время"),
    ("series", "недельные значения интереса (0–100) из этих ответов"),
    ("weight", "общий вес фразы (vpn = 1) с нижней и верхней границей"),
    ("comparison", "сами замеры веса: фраза против якоря, исходный ответ"),
    ("weight_retry", "отложенные замеры веса"),
    ("related_response", "ответы «с чем ещё ищут», исходный ответ"),
    ("related_edge", "соседние фразы из этих ответов: «чаще всего» и «растут»"),
    ("related_job", "очередь «с чем ещё ищут»"),
    ("discovery", "очередь подсказок поиска Google"),
    ("route_pause", "паузы шлюза (строка gateway) и маршрутов прежнего Hub"),
    ("branch_root", "начальные темы"),
    ("branch_policy", "ветки, которые запрещено расширять"),
    ("setting", "настройки и состояние сборщика"),
]
TABLES_SQL = "\nUNION ALL ".join(
    f"SELECT {i} AS ord, '{name}' AS \"Таблица\", '{what}' AS \"Что хранит\", count(*) AS \"Строк\" FROM {name}"
    for i, (name, what) in enumerate(TABLES)) + "\nORDER BY ord"
INTRO = """## Google Trends: как сборщик узнаёт, что ищут люди

Сборщик берёт из очереди фразу за фразой и через **шлюз** (он подбирает выход в интернет: Tor, VPN) спрашивает у **Google Trends** три вещи:
- **интерес за год** — как часто фразу искали каждую неделю;
- **общий вес** — во сколько раз её ищут чаще или реже уже измеренной фразы (за единицу взята «vpn»);
- **с чем ещё ищут** — соседние запросы; к ним добавляются подсказки поиска Google.

Каждая новая соседняя фраза встаёт в очередь — карта запросов растёт сама, как снежный ком. Ниже — живые записи базы сборщика (`trends.sqlite`, только чтение)."""


def scheme():
    """The scheme: seeds -> queue -> gateway -> Google Trends -> answers -> new phrases -> queue."""
    top, bottom = (6, 46), (62, 34)
    elements = []
    elements += flow_node("seeds", (0.5, top[0], 12, top[1]), "grey", "Начальные темы", "seeds", "seeds_note",
                          arrows=[flow_arrow("queue", (1, 0), (-1, 0))])
    elements += flow_node("queue", (16, top[0], 17, top[1]), "blue", "Очередь фраз", "pending", "queue_note",
                          arrows=[flow_arrow("gateway", (1, 0), (-1, 0))])
    elements += flow_node("gateway", (36.5, top[0], 17, top[1]), "purple", "Шлюз: выход в интернет", "gateway",
                          "gateway_note", value_color_field="gateway", arrows=[flow_arrow("trends", (1, 0), (-1, 0))])
    elements += flow_node("trends", (57, top[0], 17, top[1]), "green", "Google Trends", "fetched", "trends_note",
                          arrows=[flow_arrow("answers", (1, 0), (-1, 0))])
    elements += flow_node("answers", (77.5, top[0], 22, top[1]), "green", "Что ответил Google · за час",
                          lines=("answer_series", "answer_weight", "answer_related"),
                          arrows=[flow_arrow("added", (0, -1), (0.48, 1))])
    elements += flow_node("added", (57, bottom[0], 42.5, bottom[1]), "blue", "Новые фразы встают в очередь",
                          "added", "added_note", arrows=[flow_arrow("queue", (-1, 0), (0, -1))])
    elements.append(flow_text(
        "легенда", (0.5, 66, 33, 28),
        "Стрелки — путь фразы. Бегущий пунктир зелёный: сбор идёт; оранжевый: шлюз на паузе; "
        f"красный: ответов Google нет дольше {FLOW_STALL // 60} минут.", 13, FLOW_MUTED))
    return canvas_root("Схема сбора Trends", elements)


def page():
    d = Board()
    # 7 rows: the text fits without its own scroll from a 1280 px window with the menu docked (measured).
    d.add(panel("text", "", "", [], None, options={"mode": "markdown", "content": INTRO}, transparent=True),
          24, 7, newline=True)
    d.add(panel(
        "canvas", "Как идёт сбор: живая схема",
        "Путь фразы от очереди до ответа Google и обратно новыми фразами. Числа — из базы сборщика за последний "
        "час, обновляются вместе со страницей. Шлюз «на паузе» — сборщик сам ждёт: Google ограничил частоту или "
        "шлюз не дал выхода; после паузы сбор продолжается. Цвет стрелок — состояние всего потока.",
        [target("A", TRENDS, FLOW_SQL, time_cols=())], TRENDS,
        defaults={"mappings": value_colors(STATE_COLORS)}, options=scheme()), 24, 11, newline=True)

    d.row("Прямо сейчас")
    d.add(panel(
        "table", "Что сборщик записал в базу последним",
        "Последние записи всех видов вперемешку, свежие сверху. «Интерес за год» — получен недельный ряд "
        "фразы; «общий вес» — фразу сравнили с уже измеренной; «с чем ещё ищут» — получены соседние запросы; "
        "«новые фразы» — соседи этой фразы впервые встали в очередь (пачка — одна строка). «Выход шлюза» — через какой адрес шёл запрос "
        "(tor-… — сеть Tor, psiphon-…, opera-… — VPN).",
        [target("A", TRENDS, FEED_SQL)], TRENDS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True, "filterable": True}},
        overrides=[{"matcher": {"id": "byName", "options": "time"},
                    "properties": [{"id": "displayName", "value": "Время"}, {"id": "unit", "value": "time:HH:mm:ss"},
                                   {"id": "custom.width", "value": 90}]},
                   {"matcher": {"id": "byName", "options": "Назад"}, "properties": [{"id": "custom.width", "value": 90}]},
                   {"matcher": {"id": "byName", "options": "Событие"},
                    "properties": [{"id": "custom.width", "value": 140},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "mappings", "value": value_colors({
                                       "интерес за год": "green", "общий вес": "purple", "с чем ещё ищут": "yellow",
                                       "новые фразы": "blue"})}]},
                   {"matcher": {"id": "byName", "options": "Выход шлюза"},
                    "properties": [{"id": "custom.width", "value": 170}]}],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}), 24, 12, newline=True)

    d.row("Ритм и выходы шлюза")
    rhythm = d.add(panel(
        "timeseries", "Сколько успевает за каждые 5 минут",
        "Ответы Google и новые фразы за каждые 5 минут выбранного периода. Ровная линия — сбор идёт; провал до "
        "нуля — сбор стоял; такие промежутки дольше 5 минут отмечены цветной полосой с подписью.",
        [target("A", TRENDS, RHYTHM_SQL)], TRENDS,
        defaults={"unit": "short", "min": 0, "decimals": 0,
                  "custom": {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 12, "showPoints": "never",
                             "lineInterpolation": "smooth"}},
        overrides=[fixed_color("Интерес за год", "green"), fixed_color("С чем ещё ищут", "yellow"),
                   fixed_color("Новые фразы", "blue")],
        options=ts_options(("sum", "max", "lastNotNull"))), 24, 8, newline=True)
    d.add(panel(
        "state-timeline", "Через какие выходы шлюза шли ответы",
        "Каждая полоса — какой сетью шлюз выводил запросы в этот момент. Смена цвета — шлюз сменил выход "
        "(после отказа или по сроку); пустое место — ответов не было дольше 5 минут.",
        [target("A", TRENDS, EXITS_SQL)], TRENDS,
        defaults={"mappings": value_colors(FAMILY_COLORS), "color": {"mode": "fixed", "fixedColor": "#8e8e8e"},
                  "custom": {"fillOpacity": 75, "lineWidth": 0}},
        options={"mergeValues": True, "showValue": "auto", "alignValue": "center", "rowHeight": 0.8,
                 "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "single"}}), 16, 6)
    d.add(panel(
        "bargauge", "Доля выходов за период",
        "Сколько ответов Google пришло через каждую сеть за выбранный период.",
        [target("A", TRENDS, EXIT_SHARE_SQL, time_cols=())], TRENDS,
        defaults={"unit": "short", "min": 0, "color": {"mode": "fixed", "fixedColor": "purple"}},
        options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True, "valueMode": "color",
                 "namePlacement": "left", "sizing": "auto",
                 "reduceOptions": {"values": True, "calcs": [], "fields": "/^Ответов$/"}}), 8, 6, x=16, newline=True)

    d.row("Словарь базы", collapsed=True)
    d.add(panel(
        "table", "Таблицы trends.sqlite",
        "Что лежит в базе сборщика и сколько строк сейчас. Только чтение.",
        [target("A", TRENDS, TABLES_SQL, time_cols=())], TRENDS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}}, "unit": "locale"},
        overrides=[{"matcher": {"id": "byName", "options": "ord"},
                    "properties": [{"id": "custom.hideFrom", "value": {"viz": True, "legend": True, "tooltip": True}}]},
                   {"matcher": {"id": "byName", "options": "Таблица"}, "properties": [{"id": "custom.width", "value": 160}]},
                   {"matcher": {"id": "byName", "options": "Строк"}, "properties": [{"id": "custom.width", "value": 120}]}],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}), 24, 12, newline=True)

    annotations = [annotation("Сбор стоял", TRENDS, PAUSES_SQL, "orange", panels=[rhythm["id"]])]
    return dashboard("trends-db", "База Trends",
                     "Сбор Google Trends по живой базе сборщика: схема, что пишется сейчас, ритм, выходы шлюза, "
                     "рост карты запросов. Только чтение (D-045).",
                     d, [], annotations, "6h", LINKS, period=True,
                     refresh="1s")  # one refresh 0.2-0.5 s (D-060)
