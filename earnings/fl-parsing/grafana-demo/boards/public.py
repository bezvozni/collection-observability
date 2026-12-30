"""The pages for the internet (D-074): anyone with the address may look, nobody can do anything else.

Grafana itself is never let out: its anonymous viewer may send any query to the databases and logs. These pages
are its public dashboards, which run only the queries saved in them; stack/compose.yaml lets out nothing else.
A guest receives every column of an answer, hidden ones too. So the queries here name what they return: no
people (a Fiverr gig's address holds its seller), no logs, no local addresses, no exits of the gateway, not why it fails. Public
dashboards have no variables, header links or Tempo: a fixed period, links in a text panel.

One page serves a phone and a PC: on a wide screen the panels stand in two columns, on a phone Grafana puts them
one under another in the order of their rows."""

from typing import NamedTuple

from boards import gateway, phone
from boards.grafana import Board, dashboard, named, pause_note, target
from boards.platforms import PAUSED, PLATFORMS
from boards.trends_map import TRENDS


class Page(NamedTuple):
    uid: str
    title: str
    path: str  # the address on the site; the proxy sends it to /public-dashboards/<token>
    token: str  # an address, not a secret


# In the order of the links. A page keeps its number for good: it is its address, and guests have opened it.
PAGES = [Page(uid, title, path, f"{number:032x}") for number, uid, title, path in (
    (1, "public-now", "Всё", "/"), (2, "public-upwork", "Upwork", "/upwork"), (4, "public-trends", "Trends", "/trends"),
    (6, "public-gateway", "Шлюз", "/gateway"), (3, "public-freelancehunt", "Freelancehunt", "/freelancehunt"),
    (5, "public-fiverr", "Fiverr", "/fiverr"))]
RANGE = "6h"
REFRESH = "30s"  # the proxy keeps an answer as long: more often would show the same


def links(uid):
    """The other pages, and this one in bold. target=_self: Grafana would open a plain link inside itself, where
    /upwork does not exist."""
    items = [f"<b>{p.title}</b>" if p.uid == uid else f'<a href="{p.path}" target="_self">{p.title}</a>' for p in PAGES]
    return {"type": "text", "title": "", "transparent": True,
            "options": {"mode": "html", "content": " &nbsp; ".join(items)}}


def page(uid, title, panels):
    d = Board()
    d.add(links(uid), 24, 2, newline=True)
    top, bottoms = d.y, {}
    for item, x, w, h in panels:
        d.y = bottoms.get(x, top)
        d.add(item, w, h, x=x)
        bottoms[x] = d.y + h
    # On a phone the order is by row: (y, x).
    for p in d.panels:
        for t in p.get("targets", ()):
            if "expr" in t and p.get("interval"):
                t["interval"] = p["interval"]  # the step of the panel is the browser's; a public query needs its own
    d.panels.sort(key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    return dashboard(uid, title, "Открытая страница: видна всем в интернете, только просмотр (D-074).", d, [], [], RANGE,
                     [], refresh=REFRESH)


def verdict():
    out = phone.verdict_panel(prefix="")  # the column page: the path of the source's page
    out["fieldConfig"]["overrides"][0] = named("Площадка", ("links", [
        {"title": "Открыть", "url": "/${__data.fields.page}", "targetBlank": True}]))
    return out


def fresh(title, description, uids, limit):
    out = phone.fresh_panel(title, description, uids, limit)
    if "fiverr" in uids:
        for t in out["targets"]:
            for key in ("queryText", "rawQueryText"):
                t[key] = t[key].replace('AS "Сколько", url FROM', 'AS "Сколько" FROM')
        out["description"] = description
        for o in out["fieldConfig"]["overrides"]:
            o["properties"] = [p for p in o["properties"] if p["id"] != "links"]
    return out


def now_page():
    return page("public-now", "Сбор заказов", [
        (verdict(), 0, 12, 7),
        (gateway.counts(public=True), 12, 12, 7),
        (phone.pages_series(), 0, 12, 7),
        (phone.fresh_orders(8, fresh), 12, 12, 14),
        (phone.trends_rhythm("Google Trends: записей за 5 минут"), 0, 12, 7)])


def platform_page(p):
    uid, title = p["id"], phone.FRESH[p["id"]][0]
    return page(f"public-{uid}", f"Сбор {p['title']}", [
        *([(pause_note(), 0, 10, 4)] if uid in PAUSED else []),
        (phone.counts(p), 0, 10, 6),
        (fresh(title, f"{title}, которые сборщик нашёл последними, свежие сверху.", (uid,), 15), 10, 14, 20),
        (phone.outcome_series(p), 0, 10, 7),
        (phone.solves_series(uid), 0, 10, 7)])


# Without the gateway's note: it names the network of the last answer and may quote an error.
STATE_SQL = f"""SELECT ord, "Что", "Сейчас", CASE WHEN ord > 1 THEN "Подробно" ELSE '' END AS "Подробно" FROM (
{phone.TRENDS_STATE_SQL}
)"""


def trends_page():
    state = phone.trends_state()
    state["targets"] = [target("A", TRENDS, STATE_SQL, time_cols=())]
    state["description"] = "Работает ли сбор; «Ответы» и «Новое» — за последний час."
    return page("public-trends", "Сбор Google Trends", [
        (state, 0, 10, 11), (phone.trends_feed(), 10, 14, 20), (phone.trends_rhythm(), 0, 10, 9)])


def gateway_page():
    return page("public-gateway", "Шлюз запросов", [
        (gateway.counts(public=True), 0, 12, 6), (gateway.outcome_series(), 12, 12, 8),
        (gateway.sites_table(), 0, 12, 9), (phone.solves_series(), 12, 12, 7)])


BUILDERS = {"public-now": now_page, "public-trends": trends_page, "public-gateway": gateway_page,
            **{f"public-{p['id']}": (lambda p=p: platform_page(p)) for p in PLATFORMS}}
