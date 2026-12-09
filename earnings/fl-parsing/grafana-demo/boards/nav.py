"""The pages of the site, in the user's order, and the links every dashboard shows: a tab per page and the
three Drilldown apps. TABS is the one list of pages: site.render() builds a file per tab, the tests and
verify.py read their pages from it."""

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
]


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
]
