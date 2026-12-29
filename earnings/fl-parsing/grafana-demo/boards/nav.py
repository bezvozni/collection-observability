"""The pages of the site, in the user's order, and the links every dashboard shows: a tab per page and the
three Drilldown apps. TABS (the PC pages) and PHONE_TABS are the lists of pages: site.render() builds a file per
tab, the tests and verify.py read their pages from them."""

from typing import NamedTuple

from boards.platforms import PLATFORMS, SHORT


class Tab(NamedTuple):
    """A page: its uid, which is also its file name, and its tab."""
    uid: str
    title: str
    tooltip: str | None = None


TABS = [
    Tab("now", "Сейчас"),
    Tab("collection", "Сбор"),
    *(Tab(f"collector-{p['id']}", SHORT[p["id"]], f"Сборщик {p['title']}: этапы, виды страниц, сбои")
      for p in PLATFORMS),
    Tab("databases", "Базы"),
    Tab("trends-db", "База Trends"),
    Tab("trends-branches", "Ветки Trends"),
    Tab("trends-finds", "Находки Trends"),
    Tab("fiverr-db", "База Fiverr"),
    Tab("upwork-db", "База Upwork"),
    Tab("fh-db", "База FH"),
    Tab("visits", "Гости", "Кто открывал публичные страницы: время, IP, страница"),
]

# The phone has pages of its own (D-072): one column, few links, what the owner looks at from a phone. They are
# not tabs of the PC pages; each names the PC page with the full picture, where its link «ПК» leads.
PHONE_TABS = [
    Tab("m-now", "Всё", "Главное: идёт ли сбор, капчи, свежие заказы"),
    Tab("m-upwork", "Upwork"),
    Tab("m-freelancehunt", "FH"),
    Tab("m-trends", "Trends"),
    Tab("m-fiverr", "Fiverr"),
    Tab("m-visits", "Гости", "Кто открывал публичные страницы: время, IP, страница"),
]
PC_PAGE = {"m-now": "now", "m-upwork": "collector-upwork", "m-freelancehunt": "collector-freelancehunt",
           "m-trends": "trends-db", "m-fiverr": "collector-fiverr", "m-visits": "visits"}


def page_link(tab):
    # Pages carry no icon: the same icon on every page told nothing, and without them the pages fit beside
    # «Период» in one strip at 1536 px (D-063).
    return {"title": tab.title, **({"tooltip": tab.tooltip} if tab.tooltip else {}), "type": "link",
            "url": f"/d/{tab.uid}?kiosk"}


# The three tools keep their icons. Grafana knows only the icons external link, dashboard, question, info,
# bolt, doc, cloud; "apps" drew nothing on «Трассы». Without keepTime (D-060): a page spans a week behind its
# list «Период»; the apps open on their own default.
LINKS = [
    *map(page_link, TABS),
    {"title": "Логи", "tooltip": "Logs Drilldown", "type": "link", "url": "/a/grafana-lokiexplore-app/explore",
     "icon": "doc"},
    {"title": "Метрики", "tooltip": "Metrics Drilldown", "type": "link",
     "url": "/a/grafana-metricsdrilldown-app/drilldown", "icon": "bolt"},
    {"title": "Трассы", "tooltip": "Traces Drilldown", "type": "link", "url": "/a/grafana-exploretraces-app/explore",
     "icon": "dashboard"},
    {"title": "Моб.", "tooltip": "Страницы для телефона", "type": "link", "url": "/d/m-now?kiosk"},
]


def phone_links(uid):
    """The header of a phone page: the other phone pages and the PC page with the same subject. A page does not
    link to itself: with six links the last one started a line of its own on a 360 px screen."""
    return [*(page_link(tab) for tab in PHONE_TABS if tab.uid != uid),
            {"title": "ПК", "tooltip": "Полная страница для большого экрана", "type": "link",
             "url": f"/d/{PC_PAGE[uid]}?kiosk"}]
