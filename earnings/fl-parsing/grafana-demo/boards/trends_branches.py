"""«Ветки Trends» (D-052): the phrase map as a tree, its growth step by step and its drift off the topic."""

from boards.grafana import Board, dashboard, fixed_color, panel, target, width
from boards.nav import LINKS
from boards.sql import NBSP
from boards.trends_map import (CLOSENESS, TABLE_DEFAULTS, TABLE_OPTIONS, TIERS, TRENDS, closeness_sql, tier_column,
                               tier_sql)


# The tree in depth-first order: every phrase after its parent, the bigger branch first. `up` pairs each
# phrase with itself and its ancestors, so the size of a branch is the number of pairs of its phrase.
TREE_CTE = """WITH RECURSIVE
up(term, anc) AS (SELECT term, term FROM query
  UNION ALL SELECT u.term, q.parent FROM up u JOIN query q ON q.term = u.anc WHERE q.parent IS NOT NULL),
size(term, n) AS (SELECT anc, count(*) FROM up GROUP BY anc),
node AS (SELECT q.term, q.parent, q.depth, s.n,
  printf('%05d', row_number() OVER (PARTITION BY q.parent ORDER BY s.n DESC, q.term)) AS rk
  FROM query q JOIN size s ON s.term = q.term),
path(term, key) AS (SELECT term, rk FROM node WHERE parent IS NULL
  UNION ALL SELECT n.term, p.key || '.' || n.rk FROM node n JOIN path p ON n.parent = p.term),
seeds(n) AS (SELECT count(*) FROM query WHERE parent IS NULL)"""
STATS_SQL = """WITH v AS (SELECT tier, max(decided_at) FROM decision GROUP BY term)
SELECT (SELECT count(*) FROM query) AS "Фраз в карте",
  (SELECT count(*) FROM query WHERE depth = 1) AS "Ветвей от темы",
  (SELECT max(depth) FROM query) AS "Шагов вглубь",
  (SELECT count(*) FROM edge) AS "Связей",
  (SELECT count(*) FROM (SELECT child FROM edge GROUP BY child HAVING count(*) > 1)) AS "Перекрёстков",
  (SELECT 1.0 * sum(tier = 'main') / nullif(sum(tier IN ('main', 'lower')), 0) FROM v) AS "По теме"
"""
DEPTH_SQL = """SELECT printf('%d', depth) AS "Шаг", sum(state = 'done') AS "измерены",
  sum(state IN ('pending', 'running')) AS "ждут", sum(state = 'failed') AS "не удалось"
FROM query GROUP BY depth ORDER BY depth"""
CROSS_SQL = """SELECT child AS "Фраза", count(*) AS "Ведут сюда" FROM edge GROUP BY child
HAVING count(*) > 1 ORDER BY 2 DESC, 1 LIMIT 15"""
DRIFT_SQL = TREE_CTE + f""",
t AS (SELECT b.term AS branch, b.n AS n, {tier_sql('u.term')} AS tier
  FROM node b JOIN up u ON u.anc = b.term AND u.term <> b.term WHERE b.depth = 1)
SELECT branch AS "Ветка", sum(tier = 'по теме') AS "по теме", sum(tier = 'в стороне') AS "в стороне",
  sum(tier = 'не оценены') AS "не оценены"
FROM t GROUP BY branch ORDER BY max(n) DESC, branch LIMIT 20"""
STEPS_SQL = f"""WITH t AS (SELECT q.depth, {tier_sql('q.term')} AS tier FROM query q),
c AS (SELECT depth, sum(tier = 'по теме') AS m, sum(tier = 'в стороне') AS l, count(*) AS n FROM t GROUP BY depth)
SELECT printf('%d', depth) AS "Шаг", 1.0 * m / n AS "по теме", 1.0 * l / n AS "в стороне",
  1.0 * (n - m - l) / n AS "не оценены"
FROM c ORDER BY depth"""
TABLE_SQL = TREE_CTE + f"""
SELECT CASE WHEN n.depth = 0 THEN n.term ELSE substr('{NBSP * 60}', 1, 3 * (n.depth - 1)) || '└ ' || n.term END
    AS "Фраза",
  n.depth AS "Шаг", 1.0 * n.n / coalesce(ps.n, n.n) AS "Доля ветки выше", n.n - 1 AS "Выросло",
  (SELECT count(*) FROM edge e WHERE e.child = n.term) AS "Ведут сюда",
  {closeness_sql('n.term')} AS "Близость",
  {tier_sql('n.term')} AS "Оценка",
  CASE q.state WHEN 'done' THEN 'да' WHEN 'failed' THEN 'не удалось' ELSE 'ждёт' END AS "Измерена"
FROM path p JOIN node n ON n.term = p.term JOIN query q ON q.term = n.term LEFT JOIN size ps ON ps.term = n.parent
ORDER BY p.key"""


def page():
    d = Board()
    d.add(panel(
        "stat", "Карта запросов сейчас",
        "«Ветвей от темы» — соседние фразы, которые Google дал для самой начальной темы. «Шагов вглубь» — "
        "сколько раз подряд от соседа брали его соседей. «Связей» — все пары «фраза → соседняя фраза»; "
        "«перекрёстков» — фраз, к которым Google привёл больше чем от одной фразы. «По теме» — доля фраз, "
        "которые оценка сборщика признала близкими к начальной теме, среди уже оценённых.",
        [target("A", TRENDS, STATS_SQL, time_cols=())], TRENDS,
        defaults={"unit": "locale", "decimals": 0, "color": {"mode": "fixed", "fixedColor": "text"}},
        overrides=[{"matcher": {"id": "byName", "options": "По теме"},
                    "properties": [{"id": "unit", "value": "percentunit"}]}],
        options={"reduceOptions": {"values": False, "calcs": ["lastNotNull"], "fields": ""},
                 "orientation": "auto", "textMode": "value_and_name", "colorMode": "none", "graphMode": "none",
                 "justifyMode": "center", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 14, "valueSize": 24}}), 24, 3, newline=True)
    tiers = [fixed_color(name, color) for name, color in TIERS.items()]
    d.add(panel(
        "barchart", "Главные ветви: из чего они выросли",
        "Двадцать самых больших ветвей от начальной темы — фраз, которые Google дал для неё, — и из чего каждая "
        "выросла: зелёное — фразы по теме, "
        "оранжевое — в стороне от неё (например, «sora sofa» от «sora»), серое — ещё не оценены.",
        [target("A", TRENDS, DRIFT_SQL, time_cols=())], TRENDS,
        defaults={"unit": "short", "min": 0, "custom": {"fillOpacity": 80, "lineWidth": 0}},
        overrides=tiers,
        options={"xField": "Ветка", "orientation": "horizontal", "stacking": "normal", "showValue": "never",
                 "groupWidth": 0.8, "barWidth": 0.9,
                 "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "multi", "sort": "none"}}), 14, 12)
    d.add(panel(
        "barchart", "С каждым шагом — дальше от темы",
        "Доля фраз каждого шага: по теме, в стороне от неё, ещё не оценены. Чем дальше от начальной темы, тем "
        "чаще соседние запросы уводят к другим темам.",
        [target("A", TRENDS, STEPS_SQL, time_cols=())], TRENDS,
        defaults={"unit": "percentunit", "min": 0, "max": 1, "decimals": 0,
                  "custom": {"fillOpacity": 80, "lineWidth": 0}},
        overrides=tiers + [{"matcher": {"id": "byName", "options": "Шаг"},
                            "properties": [{"id": "unit", "value": "none"}]}],
        options={"xField": "Шаг", "orientation": "vertical", "stacking": "normal", "showValue": "never",
                 "groupWidth": 0.8, "barWidth": 0.9, "xTickLabelSpacing": 0,
                 "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "multi", "sort": "none"}}), 10, 12, x=14, newline=True)

    d.row("Как растёт карта: шаги и перекрёстки")
    d.add(panel(
        "barchart", "Как далеко фразы от начальной темы",
        "Шаг 0 — начальная тема, шаг 1 — её соседи, шаг 2 — соседи соседей и так далее. Зелёное — уже измерены, "
        "синее — ждут в очереди, красное — не удалось после пяти попыток. Чем дальше шаг, тем больше ждёт: "
        "карта растёт быстрее, чем её успевают измерить.",
        [target("A", TRENDS, DEPTH_SQL, time_cols=())], TRENDS,
        defaults={"unit": "short", "min": 0, "custom": {"fillOpacity": 80, "lineWidth": 0, "stacking": "normal"}},
        overrides=[fixed_color("измерены", "green"), fixed_color("ждут", "blue"), fixed_color("не удалось", "red")],
        options={"xField": "Шаг", "orientation": "vertical", "stacking": "normal", "showValue": "never",
                 "groupWidth": 0.8, "barWidth": 0.9, "xTickLabelSpacing": 0,
                 "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
                 "tooltip": {"mode": "multi", "sort": "none"}}), 12, 9)
    d.add(panel(
        "bargauge", "Перекрёстки: куда Google приводит отовсюду",
        "Фразы, к которым Google привёл от наибольшего числа разных фраз карты. Это узлы, где ветки сходятся: "
        "главные запросы темы.",
        [target("A", TRENDS, CROSS_SQL, time_cols=())], TRENDS,
        defaults={"unit": "none", "decimals": 0, "min": 0, "color": {"mode": "fixed", "fixedColor": "blue"}},
        options={"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True, "valueMode": "color",
                 "namePlacement": "left", "sizing": "auto",
                 "reduceOptions": {"values": True, "calcs": [], "fields": "/^Ведут сюда$/"}}), 12, 9, x=12,
          newline=True)
    d.row("Все фразы деревом")
    d.add(panel(
        "table", "Карта запросов деревом",
        "Все фразы по веткам: под каждой — фразы, найденные от неё, бóльшая ветка выше. «Доля ветки выше» — какую "
        "часть ветки над фразой составляет её собственная ветка; «выросло» — сколько фраз в ветке под фразой; «ведут сюда» — от скольких фраз Google к ней привёл; «близость» — насколько фраза "
        "по смыслу близка к начальной теме (100 % — совпадает); «оценка» — решение сборщика; «измерена» — есть ли "
        "уже её интерес за год.",
        [target("A", TRENDS, TABLE_SQL, time_cols=())], TRENDS,
        defaults=TABLE_DEFAULTS,
        overrides=[width("Шаг", 56),
                   width("Доля ветки выше", 180, unit="percentunit", decimals=0, min=0, max=1,
                         color={"mode": "fixed", "fixedColor": "blue"},
                         **{"custom.cellOptions": {"type": "gauge", "mode": "basic", "valueDisplayMode": "text"}}),
                   width("Выросло", 80), width("Ведут сюда", 100),
                   width("Близость", 90, **CLOSENESS),
                   tier_column("Оценка", 104), width("Измерена", 96)],
        options=TABLE_OPTIONS), 24, 16, newline=True)
    return dashboard("trends-branches", "Ветки Trends",
                     "Карта запросов Google Trends как дерево: какие фразы из каких выросли, где ветки сходятся и "
                     "как далеко уходят от начальной темы. Только чтение (D-052).",
                     d, [], [], "24h", LINKS, refresh="5s")  # one refresh about 2 s (D-060)
