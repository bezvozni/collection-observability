"""Panels of the collectors' OpenTelemetry shared by «Сейчас» and the collector pages: pages from Tempo,
the log from Loki, PromQL targets on the collectors' metrics."""

from boards.grafana import DURATION_PX, LOKI, PROMETHEUS, TEMPO, TIME_PX, fit, panel
from boards.platform_db import WHAT_COLORS


NOW_WINDOW = "5m"
NOW_PAGES = 30
NOW_LOG_WINDOW = "24h"  # the collectors log only start, gateway pause, a page given up, queue errors, a crash

# parser_outcome of parser_tasks_total and the parser.outcome of a «collect page» span. «postponed» (PR 154):
# the gateway was unavailable and the page waits for it; a wait, not a failure, so not orange or red.
OUTCOMES = {"done": ("новое", "green"), "unchanged": ("без изменений", "text"),
            "unavailable": ("снята", "purple"), "retry": ("повтор", "orange"), "failed": ("брошена", "red"),
            "postponed": ("отложена", "blue")}

# The longest kind of page of a platform: «портфолио» on Fiverr, «свежая выдача» on Upwork, «фрилансер» on
# Freelancehunt; the longest outcome «без изменений»; the longest error.type of the collectors
# «request_failed:ConnectionError» (its beginning says nothing, so the column fits it whole).
KIND_WIDTH = {"fiverr": fit(76), "upwork": fit(108), "freelancehunt": fit(77)}
OUTCOME_WIDTH = fit(105)
ERROR_WIDTH = fit(211)

# parser.task.kind of a «collect page» span, named as the feed names what it writes.
KINDS = {"directory": "каталог", "listing": "выдача", "search": "выдача", "head": "свежая выдача", "feed": "лента API",
         "gig": "гиг", "job": "заказ", "project": "проект", "seller": "продавец", "freelancer": "фрилансер",
         "employer": "заказчик", "reviews": "отзывы", "portfolio": "портфолио", "work": "работа", "category": "категория",
         "media": "файл"}


def service(p):
    return f"parser-{p['id']}"


def outcome_mappings():
    return [{"type": "value", "options": {name: {"text": text, "color": color, "index": i}
                                          for i, (name, (text, color)) in enumerate(OUTCOMES.items())}}]


def kind_mappings():
    return [{"type": "value", "options": {kind: {"text": text, "color": WHAT_COLORS.get(text, "text"), "index": i}
                                          for i, (kind, text) in enumerate(KINDS.items())}}]


def pages_panel(p, where="", title=None, description=None, extra=None):
    """The newest «collect page» spans of a collector: time (opens the trace), kind, outcome, how long, the
    page, and `extra` (attribute, column, width) if given. `where` narrows the spans (a TraceQL condition
    with a leading &&)."""
    selected = ["span.parser.task.kind", "span.parser.outcome"] + ([f"span.{extra[0]}"] if extra else []) + ["span.url.full"]
    query = (f'{{resource.service.name="{service(p)}" && name="collect page"{where}}}'
             f" | select({', '.join(selected)})"
             # Without the hint Tempo returns the first traces it finds, not the newest: they lagged 2 minutes.
             " with (most_recent=true)")
    # Tempo names its own columns for display (Start time, Duration): the organize step goes by them.
    names = {"Start time": "Время", "parser.task.kind": "Вид", "parser.outcome": "Исход",
             **({extra[0]: extra[1]} if extra else {}), "Duration": "Длится", "url.full": "Страница"}
    trace = {"title": "Трасса страницы", "url": "",
             "internal": {"query": {"query": "${__data.fields.traceIdHidden}", "queryType": "traceql"},
                          "datasourceUid": "tempo", "datasourceName": "Tempo"}}
    return panel(
        "table", title or f"{p['title']}: страницы сейчас",
        description or
        f"Последние {NOW_PAGES} страниц, которые собрал сборщик за {NOW_WINDOW.replace('m', ' минут')}, из трасс "
        "Tempo: вид страницы, исход, сколько длился сбор и страница. Исход: "
        "новое — записана новая версия; без изменений — страница та же; снята — 404 или 410; повтор — "
        "сбой, сборщик повторит; брошена — попытки кончились; отложена — шлюз был недоступен, страница ждёт "
        "его, это не сбой (причина шлюза — в трассе). Время открывает трассу страницы: взять задачу, "
        "запрос через шлюз, разбор, запись; страница — её адрес на площадке.",
        [{"refId": "A", "datasource": TEMPO, "queryType": "traceql", "query": query, "limit": NOW_PAGES,
          "spss": 1, "tableType": "spans"}], TEMPO,
        defaults={"custom": {"align": "left", "cellOptions": {"type": "auto"}}},
        overrides=[{"matcher": {"id": "byName", "options": "Время"},
                    "properties": [{"id": "unit", "value": "time:HH:mm:ss"}, {"id": "custom.width", "value": fit(TIME_PX)},
                                   {"id": "links", "value": [trace]}]},
                   {"matcher": {"id": "byName", "options": "Вид"},
                    "properties": [{"id": "mappings", "value": kind_mappings()},
                                   {"id": "custom.width", "value": KIND_WIDTH[p["id"]]},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}}]},
                   {"matcher": {"id": "byName", "options": "Исход"},
                    "properties": [{"id": "mappings", "value": outcome_mappings()}, {"id": "custom.width", "value": OUTCOME_WIDTH},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}}]},
                   {"matcher": {"id": "byName", "options": "Страница"},
                    "properties": [{"id": "links", "value": [{"title": "Открыть на площадке", "url": "${__value.raw}",
                                                              "targetBlank": True}]},
                                   {"id": "custom.minWidth", "value": fit(68)},
                                   {"id": "mappings", "value": [{"type": "regex", "options": {
                                       "pattern": "^https?://[^/]+(.*)$", "result": {"text": "$1", "index": 0}}}]}]},
                   {"matcher": {"id": "byName", "options": "Длится"},
                    "properties": [{"id": "unit", "value": "ns"}, {"id": "decimals", "value": 0},
                                   {"id": "custom.width", "value": fit(DURATION_PX)}]}]
        + ([{"matcher": {"id": "byName", "options": extra[1]}, "properties": [{"id": "custom.width", "value": extra[2]}]}]
           if extra else []),
        options={"showHeader": True, "cellHeight": "sm"},
        transformations=[
            {"id": "sortBy", "options": {"sort": [{"field": "time", "desc": True}]}},
            {"id": "organize", "options": {
                "excludeByName": {"traceService": True, "traceName": True, "name": True, "service.name": True,
                                  "spanID": True, "status": True},
                "indexByName": {n: i for i, n in enumerate(names)}, "renameByName": names}}])


def logs_panel(p):
    """The collector's log lines: few, so a day of them."""
    line = ('{{ if eq .severity_text "ERROR" }}✖ {{ else if hasPrefix "WARN" .severity_text }}⚠ {{ end }}'
            "{{ __line__ }}")
    return panel(
        "table", f"{p['title']}: важное за сутки",
        f"Строки лога сборщика из Loki за {NOW_LOG_WINDOW.replace('h', ' часа')}, свежие сверху: запуск, пауза "
        "шлюза, брошенная страница, ошибка очереди, падение. ✖ красным — ошибка, ⚠ оранжевым — предупреждение.",
        [{"refId": "A", "datasource": LOKI, "expr": f'{{service_name="{service(p)}"}} | line_format `{line}`',
          "queryType": "range", "maxLines": 100, "editorMode": "code"}], LOKI,
        timeFrom=NOW_LOG_WINDOW, hideTimeOverride=True,
        defaults={"custom": {"align": "left", "cellOptions": {"type": "auto"}}},
        overrides=[{"matcher": {"id": "byName", "options": "Time"},
                    "properties": [{"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "custom.width", "value": 90}]},
                   {"matcher": {"id": "byName", "options": "Line"},
                    "properties": [{"id": "custom.wrapText", "value": True},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "color", "value": {"mode": "fixed", "fixedColor": "text"}},
                                   {"id": "mappings", "value": [
                                       {"type": "regex", "options": {"pattern": "^✖", "result": {"color": "red", "index": 0}}},
                                       {"type": "regex", "options": {"pattern": "^⚠", "result": {"color": "orange", "index": 1}}}]}]},
                   # The Loki source adds the trace of a line written inside a span (D-046): a short link, not the id.
                   {"matcher": {"id": "byName", "options": "Трасса"},
                    "properties": [{"id": "custom.width", "value": 64}, {"id": "mappings", "value": [
                        {"type": "regex", "options": {"pattern": ".+", "result": {"text": "трасса", "index": 0}}}]}]}],
        options={"showHeader": False, "cellHeight": "sm"},
        transformations=[
            {"id": "organize", "options": {"excludeByName": {"labels": True, "tsNs": True, "labelTypes": True, "id": True},
                                           "indexByName": {"Time": 0, "Line": 1, "Трасса": 2}}},
            {"id": "sortBy", "options": {"sort": [{"field": "Time", "desc": True}]}}])


def log_lines(p, title):
    """The same log in a Logs panel, for a narrow place: unlike a table it wraps a long address anywhere."""
    wide = logs_panel(p)
    return panel("logs", title, wide["description"], wide["targets"], LOKI,
                 options={"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "dedupStrategy": "none",
                          "showLabels": False, "showCommonLabels": False, "enableLogDetails": False,
                          "prettifyLogMessage": False, "enableInfiniteScrolling": False, "showControls": False,
                          "fontSize": "small", "syntaxHighlighting": False},
                 timeFrom=wide["timeFrom"], hideTimeOverride=True)


def relabel(expr, label, source, pairs):
    """PromQL: a new label `label` from the values of `source`, as `pairs` (value, new value) say."""
    for value, new in pairs:
        expr = f'label_replace({expr}, "{label}", "{new}", "{source}", "{value}")'
    return expr


def kinded(expr):
    return relabel(expr, "Вид", "parser_task_kind", KINDS.items())


def instant(ref, expr, legend=None):
    out = {"refId": ref, "datasource": PROMETHEUS, "expr": expr, "instant": True, "range": False, "format": "table"}
    if legend:
        out["legendFormat"] = legend
    return out


def series(ref, expr, legend):
    return {"refId": ref, "datasource": PROMETHEUS, "expr": expr, "instant": False, "range": True,
            "legendFormat": legend}
