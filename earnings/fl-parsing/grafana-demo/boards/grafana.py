"""The dashboard model: datasources, the grid, panels, field overrides, the period list and refresh."""

from boards.sql import NOW


SQLITE = "frser-sqlite-datasource"
MIXED = {"type": "datasource", "uid": "-- Mixed --"}
DASHBOARD_DS = {"type": "datasource", "uid": "-- Dashboard --"}
EXPR = {"type": "__expr__", "uid": "__expr__"}  # server-side expressions of alert rules
# The collectors' OpenTelemetry (stack/compose.yaml): traces, logs, metrics.
TEMPO = {"type": "tempo", "uid": "tempo"}
LOKI = {"type": "loki", "uid": "loki"}
PROMETHEUS = {"type": "prometheus", "uid": "prometheus"}


def ds(uid):
    return {"type": SQLITE, "uid": uid}


class Board:
    """Grid layout. Panels of a collapsed row live inside the row and run no query until it is opened."""

    def __init__(self):
        self.panels = []
        self.y = 0
        self.next_id = 1
        self.into = None

    def add(self, panel, w, h, x=0, newline=False):
        panel["id"] = self.next_id
        self.next_id += 1
        panel["gridPos"] = {"x": x, "y": self.y, "w": w, "h": h}
        (self.into if self.into is not None else self.panels).append(panel)
        if newline:
            self.y += h
        return panel

    def row(self, title, collapsed=False):
        self.into = None
        row = self.add({"type": "row", "title": title, "collapsed": collapsed, "panels": []}, 24, 1, newline=True)
        if collapsed:
            self.into = row["panels"]


def all_panels(board):
    for p in board["panels"]:
        yield p
        yield from p.get("panels", [])


def target(ref, datasource, sql, kind="table", time_cols=("time",)):
    return {"refId": ref, "datasource": datasource, "queryText": sql, "rawQueryText": sql,
            "queryType": kind, "timeColumns": list(time_cols)}


def panel(kind, title, description, targets, datasource, defaults=None, options=None, overrides=None, **extra):
    p = {"type": kind, "title": title, "description": description, "datasource": datasource,
         "targets": targets,
         "fieldConfig": {"defaults": defaults or {}, "overrides": overrides or []},
         "options": options or {}}
    p.update(extra)
    return p


def thresholds(*steps):
    out = [{"color": steps[0], "value": None}]
    for value, color in zip(steps[1::2], steps[2::2]):
        out.append({"color": color, "value": value})
    return {"mode": "absolute", "steps": out}


def ts_options(legend_calcs=("sum", "max", "lastNotNull")):
    return {"legend": {"displayMode": "table", "placement": "right", "calcs": list(legend_calcs), "showLegend": True},
            "tooltip": {"mode": "multi", "sort": "desc"}}


def annotation(name, datasource, sql, color, enable=True, panels=None):
    """Annotation query; `panels` limits where it is drawn (default: every time panel). Its switch is hidden
    from the page header (`hide`): the bands are always drawn, and a switch only cluttered the header."""
    out = {"name": name, "datasource": datasource, "enable": enable, "hide": True, "iconColor": color,
           "target": target("Anno", datasource, sql, time_cols=("time", "timeEnd"))}
    if panels:
        out["filter"] = {"exclude": False, "ids": list(panels)}
    return out


# D-060: the user picks only from fixed periods. Grafana's time picker always offers a custom range, so it is
# hidden on every page; a page whose panels follow time shows the list «Период» instead, and each of its
# panels without a window of its own takes the window from the list. The page itself spans the longest
# period; its annotations read only the chosen period: their SQL starts at now minus the period instead of
# $__from, so the bands match the panels and a long page range costs nothing.
PERIODS = (("1 ч", "1h"), ("6 ч", "6h"), ("12 ч", "12h"), ("сутки", "24h"), ("неделя", "7d"))
PERIOD_SECONDS = {"1h": 3600, "6h": 21600, "12h": 43200, "24h": 86400, "7d": 604800}

# The user asked for a refresh every second. Grafana does not wait for the last refresh: each tick cancels the
# queries still running and sends them again (SceneRefreshPicker of @grafana/scenes, 13.3.1), so a panel whose
# query takes longer than the interval stays empty. A page refreshes every second when all its queries answer
# well within it, otherwise at the shortest interval its slowest query fits (measured, D-060).
# min_refresh_interval in grafana.ini allows 1 s.
REFRESH = "1s"
REFRESH_INTERVALS = ("1s", "5s", "10s", "30s", "1m")


def period_variable(default):
    text = {value: label for label, value in PERIODS}
    return {"type": "custom", "name": "period", "label": "Период",
            "query": ",".join(f"{label} : {value}" for label, value in PERIODS),
            "current": {"text": text[default], "value": default},
            "options": [{"text": label, "value": value, "selected": value == default} for label, value in PERIODS],
            "hide": 0, "multi": False, "includeAll": False, "allowCustomValue": False}


def dashboard(uid, title, description, board, variables, annotations, window, links, period=False, refresh=REFRESH):
    """`window` is the time the page shows, e.g. "6h". With `period` it is the default of the list «Период»."""
    if period:
        for p in all_panels({"panels": board.panels}):
            if p["type"] not in ("row", "text", "alertlist") and not p.get("timeFrom"):
                p["timeFrom"], p["hideTimeOverride"] = "$period", True
        variables = [period_variable(window)] + variables
        window = PERIODS[-1][1]
        seconds = ("(CASE '${period}' " + " ".join(f"WHEN '{v}' THEN {n}" for v, n in PERIOD_SECONDS.items())
                   + " END)")
        for a in annotations:
            for key in ("queryText", "rawQueryText"):
                a["target"][key] = a["target"][key].replace("$__from/1000", f"{NOW} - {seconds}")
    builtin = {"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"}, "enable": True,
               "hide": True, "iconColor": "rgba(0, 211, 255, 1)", "name": "Annotations & Alerts",
               "type": "dashboard"}
    return {"uid": uid, "title": title, "description": description, "tags": ["telemetry"],
            "timezone": "browser", "editable": False, "graphTooltip": 1, "schemaVersion": 41,
            "time": {"from": f"now-{window}", "to": "now"}, "refresh": refresh, "fiscalYearStartMonth": 0,
            "liveNow": False, "weekStart": "monday",
            "timepicker": {"refresh_intervals": list(REFRESH_INTERVALS), "hidden": True},
            "templating": {"list": variables},
            "annotations": {"list": [builtin] + annotations},
            "links": links, "panels": board.panels}


# D-061, the user: a table keeps only the columns it needs, and a column is as wide as its longest value, or
# as its header when the beginning of a cut value still says something (a name, an address, a title); no
# column may hide behind the right edge. Widths in px of Grafana's table font, measured in the browser
# (08.12.2026), plus the cell padding; checked at 1536 px in kiosk mode (1920 px at 125 %), where a column
# of «Сейчас» is about 463 px inside and a table beside a feed about 578 px.
CELL_PAD = 12
FILTER_PAD = 22  # the filter button of a filterable column header


def fit(*text_px, filterable=False):
    """Column width for texts `text_px` wide: the longest one, the cell padding and the filter button."""
    return max(text_px) + CELL_PAD + (FILTER_PAD if filterable else 0)


TIME_PX, CLOCK_PX = 62, 41  # «20:53:46», «20:53»
DURATION_PX = 51  # «820 ms», as wide as the header «Длится»


def pause_note():
    """The first panel of a paused platform's page (D-075)."""
    return panel("text", "На паузе", "", [], None, options={"mode": "markdown", "content": PAUSE_TEXT})


PAUSE_TEXT = "**Сбор на паузе:** его остановили намеренно, это не поломка. Ниже — то, что собрано до паузы."


def named(name, *properties):
    return {"matcher": {"id": "byName", "options": name}, "properties": [{"id": k, "value": v} for k, v in properties]}


def value_colors(colors):
    return [{"type": "value", "options": {v: {"color": c, "index": i} for i, (v, c) in enumerate(colors.items())}}]


def fixed_color(name, color):
    return {"matcher": {"id": "byName", "options": name},
            "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": color}}]}


def width(name, px, **more):
    props = [{"id": "custom.width", "value": px}] + [{"id": k, "value": v} for k, v in more.items()]
    return {"matcher": {"id": "byName", "options": name}, "properties": props}
