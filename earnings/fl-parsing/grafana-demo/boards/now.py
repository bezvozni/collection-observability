"""«Сейчас» (D-040, D-051, D-075): the home page. A column for each thing the owner works on, Upwork, Google Trends and
the gateway, and a line for the platforms on a pause."""

from boards import gateway, phone, upwork
from boards.grafana import PROMETHEUS, Board, dashboard, ds, panel
from boards.nav import LINKS
from boards.otel import NOW_WINDOW, log_lines, pages_panel, service
from boards.platform_db import FEED_STATES, feed_panel
from boards.platforms import PAUSED, PLATFORMS


COUNTS = [  # (label, colour, metric selector); «новое» always, the rest only when it happened
    ("новое", None, 'parser_tasks_total{%s, parser_outcome="done"}'),
    ("без изменений", "text", 'parser_tasks_total{%s, parser_outcome="unchanged"}'),
    ("снята", "purple", 'parser_tasks_total{%s, parser_outcome="unavailable"}'),
    ("повтор", "orange", 'parser_tasks_total{%s, parser_outcome="retry"}'),
    ("брошена", "red", 'parser_tasks_total{%s, parser_outcome="failed"}'),
    ("отложена", "blue", 'parser_tasks_total{%s, parser_outcome="postponed"}'),
    ("шлюз недоступен", "orange", 'parser_waits_total{%s, parser_wait_reason="gateway_unavailable"}'),
    ("очередь пуста", "text", 'parser_waits_total{%s, parser_wait_reason="queue_empty"}')]


def counts_panel(p):
    """Outcomes and pauses of the last minutes and the pages that can be taken now, from the metrics. A query
    per value keeps their order. «Новое» and the queue are always there, «новое» red at 0; the rest appear
    only when they happened, so a calm panel is short and a problem adds a coloured number. The queue is
    parser_queue_ready (PR 154), the real tail of work: pending also counts pages not due yet."""
    job = f'job="coding-agents/{service(p)}"'
    window = NOW_WINDOW
    targets = [{"refId": chr(65 + i), "datasource": PROMETHEUS, "instant": True, "range": False, "legendFormat": label,
                "expr": f"sum(round(increase({metric % job}[{window}])))" + (" > 0" if color else " or vector(0)")}
               for i, (label, color, metric) in enumerate(COUNTS)]
    targets.append({"refId": chr(65 + len(COUNTS)), "datasource": PROMETHEUS, "instant": True, "range": False,
                    "legendFormat": "можно собрать",
                    "expr": f"sum(parser_queue_ready{{{job}}}) or vector(0)"})
    new_color = {"id": "color", "value": {"mode": "thresholds"}}
    new_steps = {"id": "thresholds", "value": {"mode": "absolute", "steps": [{"color": "red", "value": None},
                                                                             {"color": "green", "value": 1}]}}
    overrides = [{"matcher": {"id": "byFrameRefID", "options": chr(65 + i)},
                  "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}] if color
                  else [new_color, new_steps]}
                 for i, (_, color, _) in enumerate(COUNTS)]
    return panel(
        "stat", f"{p['title']}: за {window.replace('m', ' минут')}",
        f"Из метрик сборщика (Prometheus), за {window.replace('m', ' минут')}: сколько страниц дали новое (0 — "
        "красным: сбор не пишет), сколько страниц можно собрать прямо сейчас, а если было — сколько страниц "
        "без изменений, снято с сайта (404 или 410), ушло на повтор после сбоя, брошено, отложено до шлюза "
        "(ожидание, не сбой), сколько раз сборщик ждал недоступный шлюз или пустую очередь.",
        targets, PROMETHEUS,
        defaults={"color": {"mode": "fixed", "fixedColor": "text"}, "decimals": 0, "unit": "none",
                  "noValue": "нет данных за 5 минут"},
        overrides=overrides,
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "textMode": "value_and_name", "colorMode": "value", "graphMode": "none", "justifyMode": "auto",
                 "orientation": "auto", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 12, "valueSize": 20}})


def over(window, item):
    """The panel with a window of its own: the page's is five minutes."""
    return {**item, "timeFrom": window, "hideTimeOverride": True}


def page():
    d = Board()
    p = next(p for p in PLATFORMS if p["id"] == "upwork")
    # 5 rows for the counts: with all nine values Grafana puts them in two lines; in 4 rows it squeezed them into one
    # and the labels ran over each other. The feed is that of the database page (D-047): the cheapest way found to
    # read what the collector does (D-048); the name opens the page.
    columns = (
        [(pages_panel(p), 7), (counts_panel(p), 5),
         (feed_panel(
             f"{p['title']}: что пишется в базу",
             f"Та же лента, что на странице «{upwork.PAGE.title}»: последние записи базы {p['title']} вперемешку, свежие "
             f"сверху, только чтение. {FEED_STATES} Название открывает страницу на площадке.",
             ds(p["id"]), upwork.PAGE.feed, p["id"], compact=True,
             links=[{"title": upwork.PAGE.title, "url": f"/d/{upwork.PAGE.uid}?kiosk"}]), 7),
         (log_lines(p, f"{p['title']}: важное за сутки"), 5)],
        [(phone.trends_state(), 7), (over("6h", phone.trends_rhythm("Google Trends: записей за 5 минут")), 5),
         ({**phone.trends_feed(), "title": "Google Trends: что записано последним"}, 12)],
        [(over("1h", gateway.sites_table("Шлюз: запросы по сайтам за час")), 7),
         (over("1h", gateway.counts("Шлюз: за час")), 5),
         (over("6h", gateway.outcome_series("Шлюз: запросы по исходам")), 7),
         (over("1h", gateway.failures_table("Шлюз: почему не удалось, за час")), 5)])
    for x, column in enumerate(columns):
        d.y = 0
        for item, h in column:
            d.add(item, 8, h, x=8 * x, newline=True)
    if PAUSED:
        d.add(phone.verdict_panel("На паузе", PAUSED, "collector-"), 24, 5, newline=True)
    return dashboard("now", "Сейчас", "Upwork, Google Trends и шлюз прямо сейчас; площадки на паузе — строкой внизу "
                     "(D-040, D-051, D-075).", d, [], [], NOW_WINDOW, LINKS, refresh="5s")
