"""«Шлюз» (D-075): is the request gateway answering, for which sites and why not, from its own metrics (gateway_* of
request-gateway and vpn-hub). The same panels stand on the page for the PC, for the phone and, without the networks,
the solving services and the reasons, on the public one."""

from boards import phone
from boards.collectors import SOLVES
from boards.grafana import PROMETHEUS, Board, dashboard, fit, fixed_color, named, panel, thresholds
from boards.nav import LINKS, phone_links
from boards.otel import instant, relabel, series

REQUESTS = "gateway_requests_total"
RANGE = "6h"
SITES = [("upwork", "Upwork"), ("trends", "Google Trends"), ("freelancehunt", "Freelancehunt"),
         ("freelancehunt-api", "Freelancehunt API"), ("fiverr", "Fiverr")]
NETWORKS = [("opera", "Opera VPN"), ("psiphon", "Psiphon"), ("tor", "Tor"), ("proton", "Proton VPN"),
            ("hide_me", "hide.me"), ("warp", "Cloudflare WARP")]
OUTCOMES = [("done", "успешно", "green"), ("failed", "не удалось", "red"), ("unavailable", "отказ шлюза", "orange")]
OUTCOMES_TEXT = ("Успешно — шлюз принёс страницу; не удалось — запрос дошёл до сайта, но страницы нет; отказ шлюза — "
                 "не нашлось выхода в интернет или не решилась капча.")
MERGED = {"id": "merge", "options": {}}


def total(extra="", by=""):
    return f"sum{by}(round(increase({REQUESTS}{extra}[$__range])))"


def counts(title="Шлюз: за период", public=False):
    """The gateway in one line. Without a public guest's business: how many ways out it has."""
    share = {"mode": "absolute", "steps": thresholds("red", 0.5, "orange", 0.8, "green")["steps"]}
    rows = [("запросов", total(), []),
            # >= 0 drops the share of nothing: no requests, no share.
            ("успешно", f"((sum(increase({REQUESTS}{{gateway_outcome=\"done\"}}[$__range])) or vector(0)) / "
                        f"sum(increase({REQUESTS}[$__range]))) >= 0",
             [("unit", "percentunit"), ("color", {"mode": "thresholds"}), ("thresholds", share)]),
            ("сейчас в работе", "sum(gateway_requests_active)", [])]
    if not public:
        rows.append(("выходов готово", 'sum(gateway_routes{gateway_route_state="available"})', []))
    rows.append(("останавливается", "sum(gateway_draining) > 0", [("color", {"mode": "fixed", "fixedColor": "orange"})]))
    return panel(
        "stat", title,
        "Сколько запросов сборщиков прошло через шлюз, какая доля принесла страницу и сколько запросов он делает прямо "
        "сейчас." + ("" if public else " Выходов готово — через сколько адресов он может выйти в интернет.")
        + " «Нет данных» — шлюз не присылает метрики.",
        [{"refId": chr(65 + i), "datasource": PROMETHEUS, "instant": True, "range": False, "legendFormat": label,
          "expr": expr} for i, (label, expr, _) in enumerate(rows)], PROMETHEUS,
        defaults={"color": {"mode": "fixed", "fixedColor": "text"}, "decimals": 0, "unit": "locale",
                  "noValue": "нет данных"},
        overrides=[{"matcher": {"id": "byFrameRefID", "options": chr(65 + i)},
                    "properties": [{"id": k, "value": v} for k, v in props]}
                   for i, (_, _, props) in enumerate(rows) if props],
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "textMode": "value_and_name", "colorMode": "value", "graphMode": "none", "justifyMode": "auto",
                 "orientation": "auto", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 12, "valueSize": 22}})


def outcome_series(title="Запросы шлюза по исходам"):
    return panel(
        "timeseries", title, "Чем кончились запросы за каждые 15 минут. " + OUTCOMES_TEXT,
        [series(chr(65 + i), f'sum(increase({REQUESTS}{{gateway_outcome="{outcome}"}}[15m]))', name)
         for i, (outcome, name, _) in enumerate(OUTCOMES)], PROMETHEUS, interval="15m",
        defaults={"unit": "none", "decimals": 0, "min": 0,
                  "custom": {"drawStyle": "bars", "lineWidth": 1, "fillOpacity": 70, "showPoints": "never",
                             "stacking": {"mode": "normal", "group": "A"}}},
        overrides=[fixed_color(name, color) for _, name, color in OUTCOMES], options=phone.LEGEND)


def merged(columns, key):
    """Queries A, B, C… side by side under their names, a row per value of the label `key`."""
    return [MERGED, {"id": "organize", "options": {
        "excludeByName": {"Time": True},
        "indexByName": {key[0]: 0, **{f"Value #{chr(65 + i)}": i + 1 for i in range(len(columns))}},
        "renameByName": {key[0]: key[1], **{f"Value #{chr(65 + i)}": name for i, name in enumerate(columns)}}}},
        {"id": "sortBy", "options": {"sort": [{"field": columns[0], "desc": True}]}}]


def sites_table(title="Запросы по сайтам"):
    by, duration = " by (gateway_site) ", "gateway_request_duration_seconds"
    done = f'sum{by}(increase({REQUESTS}{{gateway_outcome="done"}}[$__range]))'
    every = f"sum{by}(increase({REQUESTS}[$__range]))"

    def site(expr):
        return relabel(expr, "gateway_site", "gateway_site", SITES)
    # The mean, not p95: the gateway's time buckets are the SDK's defaults for milliseconds, 5 s is its first one.
    mean = f"(sum{by}(increase({duration}_sum[$__range])) / sum{by}(increase({duration}_count[$__range]))) >= 0"
    return phone.table(
        title, "Для каких сайтов работает шлюз: сколько запросов, какая доля принесла страницу и сколько в среднем длится "
        "запрос вместе с решением капчи. Сайта без запросов в таблице нет.",
        [instant("A", site(total(by=by) + " > 0")), instant("B", site(f"(({done} or 0 * {every}) / {every}) >= 0")),
         instant("C", site(mean))], PROMETHEUS,
        [named("Сайт", phone.WRAPPED), named("Всего", ("custom.width", fit(45)), ("unit", "locale"), ("decimals", 0)),
         named("Успешно", ("custom.width", fit(62)), ("unit", "percentunit"), ("decimals", 0)),
         named("Среднее", ("custom.width", fit(62)), ("unit", "s"), ("decimals", 0))],
        transformations=merged(("Всего", "Успешно", "Среднее"), ("gateway_site", "Сайт")))


def failures_table(title="Почему запросы не удались"):
    expr = (f'topk(10, sum by (gateway_site, error_type) (round(increase({REQUESTS}{{gateway_outcome!="done", '
            'error_type!=""}[$__range]))) > 0)')
    return phone.counted_table(
        title,
        "Причины неудач и отказов за выбранный период, частые сверху. no healthy provider — нет рабочего выхода в "
        "интернет; external bridge unavailable — нет туннеля для браузера решателя капч; request failed — сайт не "
        "ответил; attempts exhausted — попытки кончились.",
        relabel(expr, "gateway_site", "gateway_site", SITES), {"error_type": "Причина", "gateway_site": "Сайт"}, fit(96))


def routes_table():
    by = " by (gateway_route_provider) "

    def network(expr):
        return relabel(expr, "gateway_route_provider", "gateway_route_provider", NETWORKS)
    return phone.table(
        "Выходы в интернет", "Сети, через которые шлюз выходит в интернет: сколько выходов готово прямо сейчас, сколько "
        "настроено и сколько принято данных за выбранный период.",
        [instant("A", network(f'sum{by}(gateway_routes{{gateway_route_state="available"}})')),
         instant("B", network(f'sum{by}(gateway_routes{{gateway_route_state="configured"}})')),
         instant("C", network(f"sum{by}(increase(gateway_route_traffic_bytes_total"
                              '{network_io_direction="receive"}[$__range]))'))], PROMETHEUS,
        [named("Сеть", phone.WRAPPED), named("Готово", ("custom.width", fit(48)), ("decimals", 0)),
         named("Всего", ("custom.width", fit(41)), ("decimals", 0)),
         named("Принято", ("custom.width", fit(68)), ("unit", "bytes"), ("decimals", 1))],
        transformations=merged(("Готово", "Всего", "Принято"), ("gateway_route_provider", "Сеть")))


def solvers_table():
    by = " by (gateway_solver) "

    def solved(outcome):
        return f'sum{by}(round(increase({SOLVES}{{gateway_outcome="{outcome}"}}[$__range])))'
    return phone.table(
        "Кто решает капчи", "Сервисы решения капч за выбранный период: сколько решили и сколько не смогли.",
        [instant("A", solved("done")), instant("B", solved("failed"))], PROMETHEUS,
        [named("Сервис", phone.WRAPPED), named("Решено", ("custom.width", fit(56)), ("decimals", 0)),
         named("Не удалось", ("custom.width", fit(81)), ("decimals", 0))],
        transformations=merged(("Решено", "Не удалось"), ("gateway_solver", "Сервис")))


ABOUT = "Запросы шлюза: сколько удалось, для каких сайтов и почему нет, из его метрик (D-075)."


def page():
    d = Board()
    d.add(counts(), 24, 3, newline=True)
    for left, right, h in ((outcome_series(), sites_table(), 9), (failures_table(), routes_table(), 9),
                           (phone.solves_series(), solvers_table(), 8)):
        d.add(left, 12, h, x=0)
        d.add(right, 12, h, x=12, newline=True)
    return dashboard("gateway", "Шлюз", ABOUT, d, [], [], RANGE, LINKS, period=True, refresh="10s")


def phone_page():
    d = Board()
    for item, h in ((counts(), 6), (outcome_series(), 7), (sites_table(), 8), (failures_table(), 11), (routes_table(), 9),
                    (phone.solves_series(), 6), (solvers_table(), 6)):
        d.add(item, 24, h, newline=True)
    return dashboard("m-gateway", "Шлюз коротко", "Телефон: " + ABOUT, d, [], [], RANGE, phone_links("m-gateway"), period=True,
                     refresh="10s")
