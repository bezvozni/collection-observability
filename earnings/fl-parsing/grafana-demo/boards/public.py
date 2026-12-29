"""The pages for the internet (D-074): anyone with the address may look, nobody can do anything else.

Grafana itself is never let out: its anonymous viewer may send any query to the databases and logs. These pages
are its public dashboards, which run only the queries saved in them; stack/compose.yaml lets out nothing else.
A guest receives every column of an answer, hidden ones too. So the queries here name what they return: no
people (a Fiverr gig's address holds its seller), no logs, no local addresses, no exits of the gateway. Public
dashboards have no variables, header links or Tempo: a fixed period, links in a text panel.

One page serves a phone and a PC: on a wide screen the panels stand in two columns, on a phone Grafana puts them
one under another in the order of their rows."""

from typing import NamedTuple

from boards import phone
from boards.grafana import Board, dashboard, named, target
from boards.platforms import PLATFORMS
from boards.trends_map import TRENDS


class Page(NamedTuple):
    uid: str
    title: str
    path: str  # the address on the site; the proxy sends it to /public-dashboards/<token>
    token: str  # an address, not a secret


PAGES = [Page(uid, title, path, f"{i:032x}") for i, (uid, title, path) in enumerate((
    ("public-now", "Всё", "/"), ("public-upwork", "Upwork", "/upwork"),
    ("public-freelancehunt", "Freelancehunt", "/freelancehunt"), ("public-trends", "Trends", "/trends"),
    ("public-fiverr", "Fiverr", "/fiverr")), 1)]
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
    out = phone.verdict_panel()
    for t in out["targets"]:
        for key in ("queryText", "rawQueryText"):
            t[key] = t[key].replace("'m-", "'")  # the column page: the path of the platform's page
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
        (verdict(), 0, 10, 7),
        (fresh("Свежие заказы", "Последние заказы Upwork и проекты Freelancehunt вместе, новые сверху.",
               ("upwork", "freelancehunt"), 12), 10, 14, 20),
        (phone.solves_series(), 0, 10, 6),
        (phone.pages_series(), 0, 10, 7)])


def platform_page(p):
    uid, title = p["id"], phone.FRESH[p["id"]][0]
    return page(f"public-{uid}", f"Сбор {p['title']}", [
        (phone.counts(p), 0, 10, 6),
        (fresh(title, f"{title}, которые сборщик нашёл последними, свежие сверху.", (uid,), 15), 10, 14, 20),
        (phone.outcome_series(p), 0, 10, 7),
        (phone.solves_series(uid), 0, 10, 7)])


# Without the gateway's note: it names the network of the last answer and may quote an error.
STATE_SQL = f"""SELECT ord, "Что", "Сейчас", CASE WHEN ord > 1 THEN "Подробно" ELSE '' END AS "Подробно" FROM (
{phone.TRENDS_STATE_SQL}
)"""


def trends_page():
    state, rhythm, _, feed = phone.trends_page()["panels"]
    for item in (state, rhythm, feed):
        item.pop("timeFrom", None)
        item.pop("hideTimeOverride", None)
    state["targets"] = [target("A", TRENDS, STATE_SQL, time_cols=())]
    state["description"] = "Работает ли сбор; «Ответы» и «Новое» — за последний час."
    return page("public-trends", "Сбор Google Trends", [
        (state, 0, 10, 11), (feed, 10, 14, 20), (rhythm, 0, 10, 9)])


BUILDERS = {"public-now": now_page, "public-trends": trends_page,
            **{f"public-{p['id']}": (lambda p=p: platform_page(p)) for p in PLATFORMS}}
