"""The three platforms, the tables of their databases and when collection counts as standing (D-025, D-034, D-050).

The thresholds are those of the former summary on :8883, moved here with its parsers/growth.py (D-037, D-038).
Table kinds: `journal` is a record of work (a saved version, a page read), `entity` a record with a unique
natural id. «Сбор», its alert rules and the database pages count «идёт» and «стоит» by the journal tables.
"""

STALL_SECONDS = 600  # no new journal record this long: collection stands («стоит»)
STALL_MINUTES = STALL_SECONDS // 60
WINDOW = 3600  # the alert rules and the verdict count the records of the last hour

# Platforms whose collection the owner has stopped on purpose (D-075). A line here, and everywhere they are «на паузе»
# instead of «стоит», their alert rules rest, their pages go last and say so. A platform here that writes all the same
# is «идёт». Empty the line to bring one back.
PAUSED = ("freelancehunt", "fiverr")
PAUSE_COLOR = "#8e8e8e"

COLORS = {"freelancehunt": "blue", "fiverr": "green", "upwork": "orange", "trends": "purple"}
SHORT = {"freelancehunt": "FH", "fiverr": "Fiverr", "upwork": "Upwork"}


def _tables(*rows):
    return [{"table": table, "col": col, "kind": kind, "label": label, "ordered": table.endswith("_version")}
            for table, col, kind, label in rows]


# The relational layout of the collectors' results.py (07.12.2026, D-050): an entity table X (first_seen_at) and its
# versions X_version (observed_at), written only when the record changed. «ordered»: version_id is the rowid and grows
# with observed_at, so a time range is a rowid range (sql.rowid_first), not a scan. The queue keeps the last reading
# of every page (done_at): the journal of reads, version or not.
PLATFORMS = [
    {"id": "upwork", "title": "Upwork", "tables": _tables(
        ("job", "first_seen_at", "entity", "заказы"),
        ("job_card", "first_seen_at", "entity", "карточки в выдаче"),
        ("files", "downloaded_at", "entity", "файлы"),
        ("job_version", "observed_at", "journal", "версии заказов"),
        ("queue", "done_at", "journal", "прочитанные страницы"),
    )},
    {"id": "freelancehunt", "title": "Freelancehunt", "tables": _tables(
        ("project", "first_seen_at", "entity", "проекты"),
        ("bid", "first_seen_at", "entity", "ставки"),
        ("freelancer", "first_seen_at", "entity", "фрилансеры"),
        ("employer", "first_seen_at", "entity", "заказчики"),
        ("work", "first_seen_at", "entity", "работы портфолио"),
        ("review", "first_seen_at", "entity", "отзывы"),
        ("files", "downloaded_at", "entity", "файлы"),
        ("project_version", "observed_at", "journal", "версии проектов"),
        ("project_page_version", "observed_at", "journal", "версии страниц проектов"),
        ("bid_version", "observed_at", "journal", "версии ставок"),
        ("freelancer_version", "observed_at", "journal", "версии фрилансеров"),
        ("employer_version", "observed_at", "journal", "версии заказчиков"),
        ("work_version", "observed_at", "journal", "версии работ"),
        ("review_version", "observed_at", "journal", "версии отзывов"),
        ("queue", "done_at", "journal", "прочитанные страницы"),
    )},
    {"id": "fiverr", "title": "Fiverr", "tables": _tables(
        ("gig", "first_seen_at", "entity", "гиги"),
        ("seller", "first_seen_at", "entity", "продавцы"),
        ("review", "first_seen_at", "entity", "отзывы"),
        ("portfolio_project", "first_seen_at", "entity", "проекты портфолио"),
        ("listing_page", "first_seen_at", "entity", "страницы выдач"),
        ("files", "downloaded_at", "entity", "файлы"),
        ("gig_version", "observed_at", "journal", "версии гигов"),
        ("seller_version", "observed_at", "journal", "версии продавцов"),
        ("review_version", "observed_at", "journal", "версии отзывов"),
        ("portfolio_project_version", "observed_at", "journal", "версии проектов портфолио"),
        ("listing_page_version", "observed_at", "journal", "версии страниц выдач"),
        ("queue", "done_at", "journal", "прочитанные страницы"),
    )},
]


def journal(platform):
    return [t for t in platform["tables"] if t["kind"] == "journal"]


def entities(platform):
    return [t for t in platform["tables"] if t["kind"] == "entity"]


ACTIVE = [p for p in PLATFORMS if p["id"] not in PAUSED]


def standing(uid):
    """What a source without new records is called."""
    return "на паузе" if uid in PAUSED else "стоит"
