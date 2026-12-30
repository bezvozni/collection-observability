"""«Гости» (D-074): who opened the public pages, when and from what address. Only in Grafana itself: the public pages
do not link here. The same panels stand on a page for the PC and on one for the phone. nginx of stack/compose.yaml (door) writes a JSON line per opened page and per refusal.

Logs panels, not tables: they fit a PC and a phone alike, and wrap a long IPv6 address."""

from boards.grafana import LOKI, Board, dashboard, panel
from boards.nav import LINKS, phone_links

SELECTOR = '{service_name="door"} | json'
OPENED = SELECTOR + ' | page != "" | status < 400'
REFUSED = SELECTOR + ' | page = "" or status >= 400'
RANGE = "7d"
DEVICES = ("iPhone", "iPad", "Android", "Windows", "Macintosh", "Linux")  # Android before Linux: it names both
DEVICE = ("".join(
    f'{{{{ {"if" if i == 0 else "else if"} contains "{name}" .agent }}}}{name.replace("Macintosh", "Mac")}'
    for i, name in enumerate(DEVICES)) + "{{ else }}{{ trunc 60 .agent }}{{ end }}")


def lines(title, description, query, template):
    return panel("logs", title, description,
                 [{"refId": "A", "datasource": LOKI, "expr": f"{query} | line_format `{template}`", "queryType": "range",
                   "maxLines": 500, "editorMode": "code"}], LOKI,
                 defaults={"noValue": "никого не было"},
                 options={"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "dedupStrategy": "none",
                          "showLabels": False, "showCommonLabels": False, "enableLogDetails": True,
                          "prettifyLogMessage": False, "enableInfiniteScrolling": False, "showControls": False,
                          "fontSize": "default", "syntaxHighlighting": False})


def count(ref, expr):
    return {"refId": ref, "datasource": LOKI, "expr": expr, "queryType": "instant", "editorMode": "code"}


def page(uid="visits"):
    d = Board()
    d.add(panel(
        "stat", "Сколько заходили",
        "Открытия страниц и разные адреса за выбранный период. Один человек с телефона и с ПК — два адреса; "
        "адрес телефона в мобильной сети меняется сам.",
        [count("A", f"sum(count_over_time({OPENED} [$__range])) or vector(0)"),
         count("B", f"count(sum by (ip) (count_over_time({OPENED} [$__range]))) or vector(0)"),
         count("C", f"sum(count_over_time({REFUSED} [$__range])) or vector(0)")], LOKI,
        defaults={"color": {"mode": "fixed", "fixedColor": "text"}, "decimals": 0, "unit": "none"},
        overrides=[{"matcher": {"id": "byFrameRefID", "options": ref},  # Loki leaves a number without a name
                    "properties": [{"id": "displayName", "value": name}]}
                   for ref, name in (("A", "открытий"), ("B", "адресов"), ("C", "отказов"))],
        options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                 "textMode": "value_and_name", "colorMode": "value", "graphMode": "none", "justifyMode": "auto",
                 "orientation": "vertical", "wideLayout": True, "showPercentChange": False,
                 "text": {"titleSize": 14, "valueSize": 24}}), 24, 4, newline=True)
    d.add(lines("Кто заходил", "Каждое открытие публичной страницы, свежие сверху: время, IP-адрес, страница, "
                "устройство. Нажатие на строку показывает браузер целиком. Хранится 90 дней.",
                OPENED, "{{.ip}} · {{.page}} · " + DEVICE), 24, 16, newline=True)
    d.add(lines("Кому отказано", "Запросы к адресам, которых на публичном сайте нет. Обычно это роботы, которые "
                "перебирают весь интернет: наружу ничего, кроме публичных страниц, не выходит.",
                REFUSED, "{{.ip}} · {{.path}} · " + DEVICE), 24, 10, newline=True)
    return dashboard(uid, "Гости коротко" if uid.startswith("m-") else "Гости", "Кто открывал публичные страницы: время, IP, страница (D-074).", d, [], [], RANGE,
                     LINKS if uid == "visits" else phone_links(uid), period=True, refresh="30s")
