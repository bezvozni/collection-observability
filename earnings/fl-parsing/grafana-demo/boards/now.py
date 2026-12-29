"""«Сейчас» (D-040, D-051): the home page, a column per platform: pages, outcomes, the database feed, the log."""

from boards import fiverr, freelancehunt, upwork
from boards.grafana import PROMETHEUS, Board, dashboard, ds, panel
from boards.nav import LINKS
from boards.otel import NOW_WINDOW, log_lines, pages_panel, service
from boards.platform_db import FEED_STATES, feed_panel
from boards.platforms import PLATFORMS

DATABASE_PAGES = {"fiverr": fiverr.PAGE, "upwork": upwork.PAGE, "freelancehunt": freelancehunt.PAGE}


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


def page():
    d = Board()
    columns = list(zip(PLATFORMS, (0, 8, 16)))
    for p, x in columns:
        d.add(pages_panel(p), 8, 7, x=x, newline=x == 16)
    # 5 rows: with all nine values Grafana puts them in two lines; in 4 rows it squeezed them into one and the
    # labels ran over each other.
    for p, x in columns:
        d.add(counts_panel(p), 8, 5, x=x, newline=x == 16)
    # The feed of each platform's database page (D-047): one query for both pages, the cheapest way found
    # to read what the collector does (D-048). Here it is a third of the width: the name opens the page.
    for p, x in columns:
        page = DATABASE_PAGES[p["id"]]
        d.add(feed_panel(
            f"{p['title']}: что пишется в базу",
            f"Та же лента, что на странице «{page.title}»: последние записи базы {p['title']} вперемешку, свежие "
            f"сверху, только чтение. {FEED_STATES} Название открывает страницу на площадке.",
            ds(p["id"]), page.feed, p["id"], compact=True,
            links=[{"title": page.title, "url": f"/d/{page.uid}?kiosk"}]),
              8, 7, x=x, newline=x == 16)
    for p, x in columns:
        d.add(log_lines(p, f"{p['title']}: важное за сутки"), 8, 5, x=x, newline=x == 16)
    return dashboard("now", "Сейчас", "Что делают сборщики трёх площадок прямо сейчас и что пишется в их базы "
                     "(D-040, D-051).", d, [], [], NOW_WINDOW, LINKS,
                     refresh="5s")  # one refresh 3-5 s, the Fiverr feed the slowest (D-060)
