"""A page per collector (D-057): its work over the chosen period, stage by stage and kind by kind, from its
OpenTelemetry. How long a stage takes comes from Tempo's span metrics (traces_spanmetrics_*: buckets up to 128 s
and the page kind as a dimension, stack/compose.yaml); outcomes, records, queue and waits from the collector's own
metrics. parser_task_duration_seconds is not used: its buckets are the SDK defaults for milliseconds (0, 5, 10,
25, …) while it records seconds, so every page under 5 s falls into one bucket."""

from boards.grafana import PROMETHEUS, Board, dashboard, named, panel, pause_note, thresholds, ts_options
from boards.nav import LINKS
from boards.otel import (ERROR_WIDTH, NOW_PAGES, OUTCOMES, instant, kinded, logs_panel, outcome_mappings, pages_panel,
                         relabel, series, service)
from boards.platforms import PAUSED


STAGES = [  # span name of a stage and its Russian name, in the order a page goes through them
    ("wait queue", "ждать очередь"), ("take task", "взять задачу"), ("wait gateway", "ждать шлюз"),
    ("fetch page", "загрузить через шлюз"), ("parse page", "разобрать"), ("save records", "записать в базу"),
    ("collect page", "страница целиком"), ("fetch file", "загрузить файл"), ("save file", "сохранить файл"),
    ("collect file", "файл целиком")]
STAGE_SPANS = "|".join(span for span, _ in STAGES)  # not POST: the HTTP call inside «загрузить через шлюз»

# What a worker spends its time on, bottom to top: work first, then waits. Leaf spans only: «страница целиком»
# holds take task, fetch, parse and save, and «файл целиком» holds take task, fetch file and save file; the waits
# are spans of their own (checked in Tempo 08.12.2026).
WORKER_TIME = [("fetch page", "blue"), ("fetch file", "light-blue"), ("parse page", "purple"),
               ("save records", "green"), ("save file", "light-green"), ("take task", "yellow"),
               ("wait gateway", "orange"), ("wait queue", "#8e8e8e")]
COLLECTOR_RANGE = "6h"
KIND_ROWS = {"fiverr": 8, "upwork": 3, "freelancehunt": 7}  # kinds of page each collector has (07.12): table height


def staged(expr):
    """A stage name and its place in the flow (labels Этап and n) on series by span_name; a stage not named
    here keeps its span name and goes last."""
    expr = relabel(expr, "Этап", "span_name", [("(.*)", "$1")] + STAGES)
    return relabel(expr, "n", "span_name", [(".*", "99")] + [(span, f"{i:02d}") for i, (span, _) in enumerate(STAGES)])


def colored(name, color, *properties):
    return named(name, ("color", {"mode": "fixed", "fixedColor": color}),
                 ("custom.cellOptions", {"type": "color-text"}), *properties)


ZERO_DOT = [{"type": "value", "options": {"0": {"text": "·", "color": "#8e8e8e", "index": 0}}}]


def collector_counts(p):
    """The period in one line: pages and their outcomes, records written, the queue now, the slowest pages."""
    job, svc = f'job="coding-agents/{service(p)}"', service(p)
    rows = [("страниц", None, f"sum(round(increase(parser_tasks_total{{{job}}}[$__range])))")]
    rows += [(text, color, f'sum(round(increase(parser_tasks_total{{{job}, parser_outcome="{o}"}}[$__range]))) > 0')
             for o, (text, color) in OUTCOMES.items()]
    rows += [("записей", None, f"sum(round(increase(parser_records_saved_total{{{job}}}[$__range])))"),
             ("можно собрать", None, f"sum(parser_queue_ready{{{job}}})"),
             ("страница p95", None, "histogram_quantile(0.95, sum by (le) (increase(traces_spanmetrics_latency_bucket"
                                    f'{{service="{svc}", span_name="collect page"}}[$__range])))')]
    targets = [{"refId": chr(65 + i), "datasource": PROMETHEUS, "instant": True, "range": False, "legendFormat": label,
                "expr": expr} for i, (label, _, expr) in enumerate(rows)]
    overrides = [{"matcher": {"id": "byFrameRefID", "options": chr(65 + i)},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color or "text"}}]}
                 for i, (_, color, _) in enumerate(rows)]
    overrides[-1]["properties"] += [{"id": "unit", "value": "s"}, {"id": "decimals", "value": 1}]
    return panel(
        "stat", f"{p['title']}: за период",
        "Сколько страниц собрал сборщик за выбранный период и чем кончилась каждая: новое — записана новая версия; "
        "без изменений — страница та же; снята — 404 или 410; повтор — сбой, сборщик повторит; брошена — попытки "
        "кончились; отложена — шлюз был недоступен, это ожидание, не сбой. Исходы показаны, только если были. "
        "Записей — сколько записей легло в базу. Можно собрать — сколько страниц очереди можно взять прямо "
        "сейчас. Страница p95 — 95 % страниц собраны быстрее (из трасс).",
        targets, PROMETHEUS,
        defaults={"color": {"mode": "fixed", "fixedColor": "text"}, "decimals": 0, "unit": "none"},
        overrides=overrides,
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "textMode": "value_and_name", "colorMode": "value", "graphMode": "none", "justifyMode": "auto",
                 "orientation": "vertical", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 12, "valueSize": 22}})


def stages_table(p):
    """RED of each stage of a page: how many, the share that failed, how long (median and p95)."""
    svc = service(p)
    sel = f'service="{svc}", span_name=~"{STAGE_SPANS}"'
    calls = f"sum by (span_name) (increase(traces_spanmetrics_calls_total{{{sel}}}[$__range]))"
    errors = (f'sum by (span_name) (increase(traces_spanmetrics_calls_total{{{sel}, status_code="STATUS_CODE_ERROR"}}'
              f"[$__range]))")
    quantile = ("histogram_quantile({q}, sum by (span_name, le) (increase(traces_spanmetrics_latency_bucket"
                f"{{{{{sel}}}}}[$__range])))")
    targets = [instant("A", staged(f"round({calls})")),
               instant("B", staged(f"sum by (span_name) (rate(traces_spanmetrics_calls_total{{{sel}}}[$__range])) * 60")),
               instant("C", staged(f"({errors} or 0 * {calls}) / {calls}")),
               instant("D", staged(quantile.format(q=0.5))), instant("E", staged(quantile.format(q=0.95)))]
    names = {"Value #A": "Всего", "Value #B": "В минуту", "Value #C": "Сбоев", "Value #D": "Медиана",
             "Value #E": "p95"}
    return panel(
        "table", f"{p['title']}: этапы страницы",
        "Каждый этап, через который проходит страница, по порядку, за выбранный период, из трасс сборщика: "
        "сколько раз был, сколько в минуту, доля сбоев (красным — больше 5 %), медиана и p95 времени. «Страница "
        "целиком» и «файл целиком» — весь путь от задачи до записи.",
        targets, PROMETHEUS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "minWidth": 60}, "unit": "none",
                  "decimals": 0},
        overrides=[named("Этап", ("custom.width", 180)),
                   named("В минуту", ("decimals", 1)),
                   named("Сбоев", ("unit", "percentunit"), ("decimals", 1), ("custom.cellOptions", {"type": "color-text"}),
                         ("color", {"mode": "thresholds"}),
                         ("thresholds", thresholds("text", 0.0001, "orange", 0.05, "red")), ("mappings", ZERO_DOT)),
                   named("Медиана", ("unit", "s"), ("decimals", 2)), named("p95", ("unit", "s"), ("decimals", 1))],
        options={"showHeader": True, "cellHeight": "sm"},
        transformations=[{"id": "merge", "options": {}},
                         {"id": "sortBy", "options": {"sort": [{"field": "n"}]}},
                         {"id": "organize", "options": {
                             "excludeByName": {"Time": True, "span_name": True, "n": True},
                             "indexByName": {"Этап": 0, "Value #A": 1, "Value #B": 2, "Value #C": 3, "Value #D": 4,
                                             "Value #E": 5},
                             "renameByName": names}}])


def kinds_table(p):
    """Each kind of page: outcomes, records, how long, and its queue now."""
    job, svc = f'job="coding-agents/{service(p)}"', service(p)
    by = "sum by (parser_task_kind)"
    targets = [instant(chr(65 + i), kinded(f'{by} (round(increase(parser_tasks_total{{{job}, parser_outcome="{o}"}}'
                                           f"[$__range])))"))
               for i, o in enumerate(OUTCOMES)]
    n = len(targets)
    targets += [
        instant(chr(65 + n), kinded(f"{by} (round(increase(parser_records_saved_total{{{job}}}[$__range])))")),
        instant(chr(66 + n), kinded("histogram_quantile(0.95, sum by (parser_task_kind, le) (increase("
                                    f'traces_spanmetrics_latency_bucket{{service="{svc}", parser_task_kind!="", '
                                    'span_name=~"collect page|collect file"}[$__range])))')),
        instant(chr(67 + n), kinded(f"{by} (parser_queue_ready{{{job}}})")),
        instant(chr(68 + n), kinded(f'{by} (parser_queue_size{{{job}, parser_queue_status="pending"}})')),
        instant(chr(69 + n), kinded(f'{by} (parser_queue_size{{{job}, parser_queue_status="done"}})'))]
    names = {f"Value #{chr(65 + i)}": text for i, (text, _) in enumerate(OUTCOMES.values())}
    names.update({f"Value #{chr(65 + n)}": "записей", f"Value #{chr(66 + n)}": "p95",
                  f"Value #{chr(67 + n)}": "можно собрать", f"Value #{chr(68 + n)}": "ждут всего",
                  f"Value #{chr(69 + n)}": "собрано всего"})
    order = {"Вид": 0, **{ref: i + 1 for i, ref in enumerate(names)}}
    overrides = [named("Вид", ("custom.width", 120))]
    overrides += [colored(text, color, ("mappings", ZERO_DOT)) for text, color in OUTCOMES.values()]
    overrides += [named("p95", ("unit", "s"), ("decimals", 1)), named("записей", ("mappings", ZERO_DOT))]
    return panel(
        "table", f"{p['title']}: виды страниц",
        "Каждый вид страницы за выбранный период: чем кончились страницы (· — не было), сколько записей легло в "
        "базу, p95 времени страницы целиком (из трасс, с 07.12 22:30), и очередь сейчас: можно собрать — готовы "
        "прямо сейчас; ждут всего — в очереди, включая те, чей срок ещё не пришёл; собрано всего — прочитаны "
        "хотя бы раз.",
        targets, PROMETHEUS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "minWidth": 60}, "unit": "none",
                  "decimals": 0},
        overrides=overrides, options={"showHeader": True, "cellHeight": "sm"},
        transformations=[{"id": "merge", "options": {}},
                         {"id": "organize", "options": {"excludeByName": {"Time": True, "parser_task_kind": True},
                                                        "indexByName": order, "renameByName": names}},
                         {"id": "sortBy", "options": {"sort": [{"field": "собрано всего", "desc": True}]}}])


def outcome_series(p):
    job = f'job="coding-agents/{service(p)}"'
    overrides = [named(o, ("displayName", text), ("color", {"mode": "fixed", "fixedColor": color}))
                 for o, (text, color) in OUTCOMES.items()]
    return panel(
        "timeseries", f"{p['title']}: страниц в минуту по исходам",
        "Сколько страниц в минуту кончилось каждым исходом. Линии не сложены: каждая — своё число. Шкала "
        "логарифмическая: всплеск повторов не прижимает к нулю редкие исходы.",
        [series("A", f"sum by (parser_outcome) (rate(parser_tasks_total{{{job}}}[$__rate_interval])) * 60",
                "{{parser_outcome}}")], PROMETHEUS,
        defaults={"unit": "none", "decimals": 1,
                  "custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": True,
                             "scaleDistribution": {"type": "log", "log": 10}}},
        overrides=overrides, options=ts_options(("mean", "max", "lastNotNull")))


def workers_series(p):
    """How many workers do what, from the seconds the stages took per second of time: the height is the
    number of busy workers, the colours what they are busy with."""
    svc = service(p)
    names = dict(STAGES)
    targets = [series(chr(65 + i), f'sum(rate(traces_spanmetrics_latency_sum{{service="{svc}", span_name="{span}"}}'
                                   "[15m]))", names[span])
               for i, (span, _) in enumerate(WORKER_TIME)]
    overrides = [{"matcher": {"id": "byFrameRefID", "options": chr(65 + i)},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]}
                 for i, (_, color) in enumerate(WORKER_TIME)]
    return panel(
        "timeseries", f"{p['title']}: чем заняты работники",
        "Сколько работников сборщика в среднем одновременно делают каждое дело, по пятиминуткам. Высота — "
        "сколько работников заняты всего; синее — загрузка через шлюз, фиолетовое и зелёное — разбор и запись, "
        "оранжевое — ждут недоступный шлюз, серое — ждут пустую очередь, им нечего делать. Из трасс: секунды "
        "этапов за секунду времени, скользящее среднее за 15 минут: трассы долгих этапов приходят, когда этап кончился.",
        targets, PROMETHEUS, interval="5m",
        defaults={"unit": "none", "decimals": 1, "min": 0,
                  "custom": {"lineWidth": 1, "fillOpacity": 70, "showPoints": "never", "spanNulls": True,
                             "stacking": {"mode": "normal", "group": "A"}}},
        overrides=overrides, options=ts_options(("mean", "lastNotNull")))


def queue_series(p):
    job = f'job="coding-agents/{service(p)}"'
    return panel(
        "timeseries", f"{p['title']}: можно собрать по видам",
        "Сколько страниц каждого вида можно взять прямо сейчас — настоящий хвост работы. Растёт — страниц "
        "находится больше, чем сборщик успевает; падает — догоняет. Шкала логарифмическая: тысячи файлов не "
        "прижимают к нулю единицы гигов.",
        [series("A", f'sum by ("Вид") (' f"{kinded(f'parser_queue_ready{{{job}}}')})", "{{Вид}}")], PROMETHEUS,
        defaults={"unit": "none", "decimals": 0,
                  "custom": {"lineWidth": 2, "fillOpacity": 0, "showPoints": "never", "spanNulls": True,
                             "scaleDistribution": {"type": "log", "log": 10}}},
        options=ts_options(("min", "max", "lastNotNull")))


def failures_table(p):
    job = f'job="coding-agents/{service(p)}"'
    expr = kinded(f"sum by (parser_task_kind, parser_outcome, error_type) (round(increase(parser_tasks_total{{{job}, "
                  f'parser_outcome=~"retry|failed", error_type!=""}}[$__range]))) > 0')
    return panel(
        "table", f"{p['title']}: сбои по причинам",
        "Почему страницы ушли на повтор или были брошены, за выбранный период: вид страницы, исход и причина. "
        "Число — HTTP-статус сайта; request_failed:… — запрос через шлюз не прошёл (таймаут, соединение, "
        "прокси); ParseError — страница пришла, но не разобралась; attempts_exhausted — шлюз исчерпал попытки.",
        [instant("A", expr)], PROMETHEUS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "minWidth": 60}, "decimals": 0},
        overrides=[named("Исход", ("mappings", outcome_mappings()), ("custom.cellOptions", {"type": "color-text"}),
                         ("custom.width", 74)),
                   named("Вид", ("custom.width", 120)), named("Сколько", ("custom.width", 70))],
        options={"showHeader": True, "cellHeight": "sm"},
        transformations=[
            {"id": "organize", "options": {
                "excludeByName": {"Time": True, "parser_task_kind": True},
                "indexByName": {"Вид": 0, "parser_outcome": 1, "error_type": 2, "Value": 3},
                "renameByName": {"parser_outcome": "Исход", "error_type": "Причина", "Value": "Сколько"}}},
            {"id": "sortBy", "options": {"sort": [{"field": "Сколько", "desc": True}]}}])


# The request gateway's CAPTCHA solves for this site (request-gateway session_manager/telemetry.py, D-156 there):
# gateway_captcha_solves_total by gateway_solver, gateway_outcome (done or failed) and error_type, and
# gateway_captcha_cost (USD of the done solves at REQUEST_GATEWAY_SOLVE_PRICES; no price, no series: unknown, not
# zero). The cost's unit suffix is left to a name match: the exporter decides it. Issue #21.
SOLVES = "gateway_captcha_solves_total"
COST = '{__name__=~"gateway_captcha_cost.*_total", gateway_site="%s"}'


def captcha_series(p):
    site = p["id"]
    return panel(
        "timeseries", f"{p['title']}: капчи шлюза по сервисам",
        "Сколько капч для этой площадки шлюз решил (done) и не смог решить (failed) за каждые 5 минут, по "
        "сервисам решения (CapSolver, CaptchaAI, Capzy, The Impulse). Много failed при малом done — сбор стоит на "
        "капчах; причины — в таблице рядом. Из метрик шлюза.",
        [series("A", f'sum by (gateway_solver, gateway_outcome) (increase({SOLVES}{{gateway_site="{site}"}}[5m]))',
                "{{gateway_solver}} {{gateway_outcome}}")], PROMETHEUS, interval="5m",
        defaults={"unit": "none", "decimals": 0, "min": 0,
                  "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 70, "showPoints": "never",
                             "stacking": {"mode": "normal", "group": "A"}}},
        overrides=[{"matcher": {"id": "byRegexp", "options": "/ done$/"},
                    "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "green"}}]}],
        options=ts_options(("sum", "lastNotNull")))


def captcha_table(p):
    site = p["id"]
    solves = (f'sum by (gateway_solver, gateway_outcome, error_type) (round(increase({SOLVES}{{gateway_site="{site}"}}'
              "[$__range]))) > 0")
    return panel(
        "table", f"{p['title']}: капчи за период",
        "Капчи этой площадки за выбранный период: сервис, исход, причина неудачи и сколько. "
        "external_bridge_unavailable — у шлюза нет туннеля Pinggy для браузера решателя; другие причины — отказы "
        "самого сервиса.",
        [instant("A", solves)], PROMETHEUS,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "minWidth": 60}, "decimals": 0},
        overrides=[named("Сервис", ("custom.width", 100)), named("Исход", ("custom.width", 70)),
                   named("Сколько", ("custom.width", 80))],
        options={"showHeader": True, "cellHeight": "sm"},
        transformations=[
            {"id": "organize", "options": {
                "excludeByName": {"Time": True},
                "indexByName": {"gateway_solver": 0, "gateway_outcome": 1, "error_type": 2, "Value": 3},
                "renameByName": {"gateway_solver": "Сервис", "gateway_outcome": "Исход", "error_type": "Причина",
                                 "Value": "Сколько"}}},
            {"id": "sortBy", "options": {"sort": [{"field": "Сколько", "desc": True}]}}])


def captcha_cost(p):
    return panel(
        "stat", "Расход на капчи",
        "Оценка шлюза за выбранный период: решённые капчи × цена сервиса из REQUEST_GATEWAY_SOLVE_PRICES. Это не "
        "списание сервиса: точный остаток — в кабинетах CapSolver и CaptchaAI. «Цены не заданы» — у шлюза нет цен, "
        "расход неизвестен, а не ноль.",
        [instant("A", f"sum(increase({COST % p['id']}[$__range]))")], PROMETHEUS,
        defaults={"unit": "currencyUSD", "decimals": 2, "noValue": "цены не заданы",
                  "color": {"mode": "fixed", "fixedColor": "text"}},
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "colorMode": "value", "graphMode": "none", "textMode": "value", "justifyMode": "center"})


def page(p):
    d = Board()
    if p["id"] in PAUSED:
        d.add(pause_note(), 24, 3, newline=True)
    d.add(collector_counts(p), 24, 3, newline=True)
    d.add(stages_table(p), 11, 12, x=0)
    d.add(workers_series(p), 13, 12, x=11, newline=True)
    d.add(kinds_table(p), 24, KIND_ROWS[p["id"]] + 3, newline=True)
    d.add(outcome_series(p), 12, 8, x=0)
    d.add(queue_series(p), 12, 8, x=12, newline=True)
    d.add(failures_table(p), 10, 9, x=0)
    d.add(pages_panel(
        p, ' && (status = error || span.parser.outcome = "failed")', f"{p['title']}: последние сбои",
        f"Последние {NOW_PAGES} страниц за выбранный период, на которых этап кончился ошибкой или страница брошена, "
        "из трасс: вид, исход, причина, длительность, страница. Время открывает трассу: видно, на каком этапе "
        "и почему.", extra=("error.type", "Причина", ERROR_WIDTH)),
          14, 9, x=10, newline=True)
    d.add(captcha_series(p), 9, 9, x=0)
    d.add(captcha_table(p), 10, 9, x=9)
    d.add(captcha_cost(p), 5, 9, x=19, newline=True)
    d.add(logs_panel(p), 24, 9, newline=True)
    return dashboard(f"collector-{p['id']}", f"Сборщик {p['title']}",
                     f"Работа сборщика {p['title']} за выбранный период по этапам и видам страниц, из его "
                     "OpenTelemetry (D-057).", d, [], [], COLLECTOR_RANGE, LINKS, period=True,
                     refresh="5s")  # one refresh 0.4-1.4 s, up to 4 s under load (D-060)
