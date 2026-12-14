"""«База Fiverr»: what the Fiverr collector writes into fiverr.sqlite."""

from boards.grafana import ds, fit
from boards.platform_db import (FILE_EVENTS, DatabasePage, cents, database_page, feed_sql, first_version, platform_flow,
                                platform_flow_sql, platform_pauses, platform_rhythm, queue_errors, version_events)
from boards.sql import epoch


FIVERR = ds("fiverr")
WHAT = {"directory": "каталог", "listing": "выдача", "gig": "гиг", "seller": "продавец", "reviews": "отзывы",
        "portfolio": "портфолио", "media": "файл", "sitemap": "карта сайта"}
SELLER_LEVEL = ("CASE v.level WHEN 'NEW_SELLER' THEN 'новый продавец' WHEN 'LEVEL_ONE' THEN 'уровень 1' "
                "WHEN 'LEVEL_TWO' THEN 'уровень 2' WHEN 'TOP_RATED' THEN 'топ' WHEN 'NO_LEVEL' THEN 'без уровня' "
                "ELSE v.level END")
LAST_SEGMENT = "substr({0}, length(rtrim({0}, replace({0}, '/', ''))) + 1)"


def listing(path, filters):
    """A listing in words: last category segment, sorting, seller filter ('filter=new&ref=seller_language%3Aru')."""
    return (f"replace({LAST_SEGMENT.format(path)}, '-', ' ') || CASE WHEN {filters} LIKE '%filter=new%' THEN ' · новые' "
            f"WHEN {filters} LIKE '%filter=rating%' THEN ' · по рейтингу' ELSE '' END || CASE "
            f"WHEN {filters} LIKE '%seller_language%3A%' THEN ' · язык ' || substr({filters}, instr({filters}, 'seller_language%3A') + 18, 2) "
            f"WHEN {filters} LIKE '%seller_location%3A%' THEN ' · страна ' || substr({filters}, instr({filters}, 'seller_location%3A') + 18, 2) "
            f"ELSE '' END")


FEED_SQL = feed_sql([
    version_events("gig_version", "gig_id", "гиг", "coalesce(v.title, 'гиг ' || v.gig_id)",
                   f"'продавец ' || coalesce(v.seller_username, '?') || coalesce(' · от ' || {cents('v.min_price_cents')}, '')"
                   " || coalesce(' · отзывов: ' || v.reviews_count, '')", "v.url", 20),
    version_events("seller_version", "username", "продавец", "coalesce(v.display_name || ' · ', '') || v.username",
                   f"coalesce({SELLER_LEVEL}, '') || coalesce(' · ' || v.country, '') || coalesce(' · гигов: ' || v.approved_gigs, '')",
                   "'https://www.fiverr.com/' || v.username", 10),
    version_events("review_version", "review_id", "отзыв", "coalesce(v.reviewer, 'покупатель') || coalesce(' · ' || v.reviewer_country, '')",
                   "CASE WHEN v.rating IS NULL THEN '' ELSE printf('%g★ ', v.rating) END || substr(coalesce(v.comment, ''), 1, 100)",
                   "(SELECT g.url FROM gig_version g WHERE g.gig_id = v.gig_id ORDER BY g.observed_at DESC LIMIT 1)", 15),
    version_events("portfolio_project_version", "project_id", "портфолио", "coalesce(v.title, 'работа ' || v.project_id)",
                   "'продавец ' || coalesce(v.seller_username, '?') || coalesce(' · файлов: ' || v.items, '')",
                   "'https://www.fiverr.com/' || v.seller_username", 8),
    version_events("listing_page_version", "page_url", "выдача", f"{listing('v.path', 'v.filters')} || ' · стр. ' || v.page",
                   "'гигов на странице: ' || (SELECT count(*) FROM listing_page_gig o WHERE o.version_id = v.version_id)"
                   " || coalesce(' · всего в выдаче: ' || v.reported_total, '')", "v.page_url", 8),
    FILE_EVENTS,
    queue_errors(WHAT),
])
PAGE = DatabasePage("fiverr-db", "База Fiverr", FEED_SQL)
NEW_GIGS_SQL = f"""SELECT {epoch('v.observed_at')} AS time, v.title AS "Гиг", v.seller_username AS "Продавец",
  {cents('v.min_price_cents')} AS "Цена", v.reviews_count AS "Отзывов",
  coalesce((SELECT {listing('l.path', 'l.filters')} FROM listing_page_gig o JOIN listing_page_version l ON l.version_id = o.version_id
    WHERE o.gig_id = v.gig_id ORDER BY o.version_id LIMIT 1), 'не из выдачи') AS "Где найден", v.url
FROM gig_version v WHERE {first_version('gig_version', 'gig_id')} ORDER BY v.version_id DESC LIMIT 40"""
VERSIONS = [("gig_version", "Гиги"), ("seller_version", "Продавцы"), ("review_version", "Отзывы"),
            ("portfolio_project_version", "Портфолио"), ("listing_page_version", "Выдачи")]
FLOW_SQL = platform_flow_sql(
    ("directory", "listing"), "страниц каталога и выдач прочитано; каждый гиг выдачи — ссылка в очередь",
    [[("gig", "гиги"), ("seller", "продавцы")], [("reviews", "отзывы"), ("portfolio", "портфолио")],
     [("listing", "выдачи"), ("directory", "каталог")]],
    [[("gig_version", "gig_id", "гиги"), ("seller_version", "username", "продавцы")],
     [("review_version", "review_id", "отзывы")],
     [("portfolio_project_version", "project_id", "портфолио"), ("listing_page_version", "page_url", "выдачи")]])
RHYTHM_SQL = platform_rhythm(VERSIONS)
PAUSES_SQL = platform_pauses(VERSIONS, "Записей Fiverr")
INTRO = """## Fiverr: как сборщик собирает гиги украино- и русскоязычных продавцов

Сборщик обходит **каталог** Fiverr и читает **выдачи категорий** с фильтром продавца (язык uk или ru, страна UA, RU или BY) по рейтингу и по новизне. Ссылки на **гиги** (услуги продавцов), их **продавцов**, **отзывы** и **портфолио** встают в **очередь**, и работники читают их через **шлюз запросов** — он выводит запрос в интернет и проходит защиту сайта.

Прочитанное ложится в базу `fiverr.sqlite` (картинки и видео — файлами): у каждого вида записей своя таблица и таблица версий, новая версия пишется, только когда запись изменилась. Выдачи перечитываются раз в сутки, гиги, продавцы и отзывы — раз в неделю, портфолио — раз в месяц. Ниже — живые записи базы (только чтение)."""
TABLES = [
    ("queue", "очередь сборщика: страница, вид, состояние, последнее чтение, когда читать снова, ошибка"),
    ("listing_page", "страницы выдач категорий"),
    ("listing_page_version", "версии страниц выдач: путь, фильтр, сколько всего в выдаче"),
    ("listing_page_gig", "место каждого гига на странице выдачи"),
    ("gig", "гиги"),
    ("gig_version", "версии гигов: название, продавец, категория, рейтинг, цена"),
    ("gig_package", "пакеты гига: цена, срок, правки"),
    ("gig_package_feature", "что входит в пакет"),
    ("gig_media", "картинки и видео гига"),
    ("gig_tag", "теги гига"),
    ("gig_attribute", "свойства гига"),
    ("gig_faq", "вопросы и ответы гига"),
    ("seller", "продавцы"),
    ("seller_version", "версии продавцов: уровень, страна, рейтинг, заказы"),
    ("seller_gig", "гиги в профиле продавца"),
    ("seller_skill", "навыки продавца"),
    ("seller_language", "языки продавца"),
    ("seller_education", "образование продавца"),
    ("seller_certification", "сертификаты продавца"),
    ("seller_work_experience", "опыт работы продавца"),
    ("review", "отзывы"),
    ("review_version", "версии отзывов: покупатель, страна, оценка, текст, цена заказа"),
    ("portfolio_project", "работы портфолио"),
    ("portfolio_project_version", "версии работ портфолио"),
    ("portfolio_item", "картинки и видео работы"),
    ("portfolio_industry", "отрасли работы"),
    ("category", "категории Fiverr"),
    ("subcategory", "подкатегории Fiverr"),
    ("nested_subcategory", "вложенные подкатегории Fiverr"),
    ("tag", "теги"),
    ("skill", "навыки"),
    ("industry", "отрасли"),
    ("files", "скачанные файлы: размер, тип, путь"),
    ("file_place", "где лежит скачанный файл: на ПК, ждёт выгрузки или на Google Диске, путь там"),
]


def page():
    return database_page(
        PAGE, "fiverr", FIVERR, INTRO, FLOW_SQL, platform_flow("Fiverr", "Каталог и выдачи · за час"),
        ("Новые гиги: только что прочитаны",
         "Последние 40 гигов, чья страница прочитана впервые, свежие сверху. Цена — от, в долларах; «Где найден» — "
         "первая выдача с этим гигом: категория, сортировка и фильтр продавца. Гиг открывает его страницу.",
         # Seller and listing by their header: their beginning says enough; the price up to «$10000».
         NEW_GIGS_SQL, {"Продавец": fit(70), "Цена": fit(51, 35), "Отзывов": fit(41, 60), "Где найден": fit(80)}, "Гиг"),
        RHYTHM_SQL, PAUSES_SQL, TABLES, "fiverr.sqlite",
        "30s")  # one refresh 8-13 s, most of it the pause bands over gig_version (D-060)
