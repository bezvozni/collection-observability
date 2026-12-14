"""«База Freelancehunt»: what the Freelancehunt collector writes into freelancehunt.sqlite."""

from boards.grafana import ds, fit
from boards.platform_db import (FILE_EVENTS, DatabasePage, database_page, feed_sql, money, platform_flow,
                                platform_flow_sql, platform_pauses, platform_rhythm, queue_errors, queue_reads,
                                version_events)
from boards.sql import epoch


FH = ds("freelancehunt")
WHAT = {"feed": "лента API", "project": "проект", "employer": "заказчик", "freelancer": "фрилансер",
        "reviews": "отзывы", "work": "работа", "media": "файл"}
PROJECT = "(SELECT p.{1} FROM project_version p WHERE p.project_id = {0} ORDER BY p.observed_at DESC LIMIT 1)"
BIDS = "(SELECT count(DISTINCT b.bid_id) FROM bid_version b WHERE b.project_id = {0})"
PROFILE = "'https://freelancehunt.com/{1}/' || {0} || '.html'"
FEED_SQL = feed_sql([
    version_events("project_version", "project_id", "проект", "v.title",
                   f"coalesce({money('v.budget_cents', 'v.currency')} || ' · ', 'бюджет не указан · ') || 'ставок: ' || "
                   f"{BIDS.format('v.project_id')}", "v.url", 12),
    version_events("project_page_version", "project_id", "страница проекта", "coalesce(v.title, v.project_id)",
                   "'просмотров: ' || coalesce(v.views, '?') || ' · ставок: ' || coalesce(v.bids_count, '?')"
                   " || CASE WHEN v.bids_hidden_notice THEN ' (часть скрыта)' ELSE '' END",
                   PROJECT.format("v.project_id", "url"), 10),
    version_events("bid_version", "bid_id", "ставка",
                   f"coalesce(v.freelancer_login, '?') || coalesce(' · ' || {money('v.amount_cents', 'v.currency')}, '')"
                   " || coalesce(' · ' || v.days || ' дн.', '')",
                   f"'к проекту: ' || coalesce({PROJECT.format('v.project_id', 'title')}, v.project_id)",
                   PROJECT.format("v.project_id", "url"), 15),
    version_events("freelancer_version", "login", "фрилансер", "coalesce(v.name || ' · ', '') || v.login",
                   "coalesce(v.availability || ' · ', '') || 'отзывов: ' || coalesce(v.reviews_count, '?')",
                   PROFILE.format("v.login", "freelancer"), 8),
    version_events("employer_version", "login", "заказчик", "coalesce(v.name || ' · ', '') || v.login",
                   "'проектов: ' || coalesce(v.projects, '?') || ' · отзывов: ' || coalesce(v.reviews_count, '?')",
                   PROFILE.format("v.login", "employer"), 6),
    version_events("work_version", "work_id", "работа", "coalesce(v.title, 'работа ' || v.work_id)",
                   "'фрилансер ' || coalesce(v.freelancer_login, '?')", "v.url", 8),
    version_events("review_version", "review_id", "отзыв",
                   "CASE v.about WHEN 'employer' THEN 'о заказчике ' || v.employer_login ELSE 'о фрилансере ' || "
                   "v.freelancer_login END || coalesce(' · ' || v.grade || '★', '')",
                   "substr(coalesce(v.comment, ''), 1, 100)",
                   "CASE v.about WHEN 'employer' THEN " + PROFILE.format("v.employer_login", "employer")
                   + " ELSE " + PROFILE.format("v.freelancer_login", "freelancer") + " END", 6),
    queue_reads(("feed",), WHAT, "'читается раз в минуту'", 2),
    FILE_EVENTS,
    queue_errors(WHAT),
])
PAGE = DatabasePage("fh-db", "База Freelancehunt", FEED_SQL)
NEW_PROJECTS_SQL = f"""SELECT {epoch('p.first_seen_at')} AS time, v.title AS "Проект",
  {money('v.budget_cents', 'v.currency')} AS "Бюджет", {BIDS.format('p.project_id')} AS "Ставок",
  v.employer_login AS "Заказчик", v.url
FROM (SELECT * FROM project ORDER BY first_seen_at DESC LIMIT 30) p
  LEFT JOIN project_version v ON v.version_id = p.current_version_id
ORDER BY p.first_seen_at DESC"""
VERSIONS = [("project_version", "Проекты"), ("project_page_version", "Страницы проектов"), ("bid_version", "Ставки"),
            ("freelancer_version", "Фрилансеры"), ("employer_version", "Заказчики"), ("work_version", "Работы"),
            ("review_version", "Отзывы")]
FLOW_SQL = platform_flow_sql(
    ("feed",), "чтений ленты API, раз в минуту; новый проект — его страница и заказчик в очередь",
    [[("feed", "лента"), ("project", "проекты")], [("employer", "заказчики"), ("freelancer", "фрилансеры")],
     [("reviews", "отзывы"), ("work", "работы")]],
    [[("project_version", "project_id", "проекты"), ("bid_version", "bid_id", "ставки")],
     [("employer_version", "login", "заказчики"), ("freelancer_version", "login", "фрилансеры")],
     [("review_version", "review_id", "отзывы"), ("work_version", "work_id", "работы")]])
RHYTHM_SQL = platform_rhythm(VERSIONS)
PAUSES_SQL = platform_pauses(VERSIONS, "Записей Freelancehunt")
INTRO = """## Freelancehunt: как сборщик следит за проектами и ставками

Раз в минуту сборщик читает первую страницу **ленты проектов API Freelancehunt**: она даёт каждый новый проект и ведёт к его странице и **заказчику**. **Страницу проекта** со **ставками** сборщик читает через **шлюз запросов** (он выводит запрос в интернет и проходит защиту сайта) и перечитывает каждые 6 часов, пока проект принимает ставки. Страница ведёт к заказчику и к каждому автору ставки; у профиля сборщик читает **отзывы**, у фрилансера — **работы портфолио**, а вложения и картинки скачивает **файлами**.

В базу `freelancehunt.sqlite` новая версия записи пишется, только когда запись изменилась. Профили и отзывы перечитываются раз в неделю, работы — раз в месяц. Ниже — живые записи базы (только чтение), они обновляются вместе со страницей."""
TABLES = [
    ("queue", "очередь сборщика: страница, вид, состояние, последнее чтение, когда читать снова, ошибка"),
    ("project", "проекты"),
    ("project_version", "версии проектов из ленты API: название, бюджет, статус, заказчик, сроки"),
    ("project_page", "страницы проектов"),
    ("project_page_version", "версии страниц проектов: просмотры, ставки, категория"),
    ("project_skill", "навыки проекта"),
    ("project_tag", "теги проекта"),
    ("project_update", "уточнения заказчика к проекту"),
    ("project_attachment", "вложения страницы проекта"),
    ("project_status", "статусы проектов"),
    ("bid", "ставки"),
    ("bid_version", "версии ставок: фрилансер, сумма, срок, текст"),
    ("bid_work", "работы портфолио, приложенные к ставке"),
    ("employer", "заказчики"),
    ("employer_version", "версии профилей заказчиков"),
    ("freelancer", "фрилансеры"),
    ("freelancer_version", "версии профилей фрилансеров"),
    ("freelancer_skill", "навыки и цены фрилансера"),
    ("freelancer_specialization", "специализации и место в рейтинге"),
    ("freelancer_language", "языки фрилансера"),
    ("freelancer_tag", "теги фрилансера"),
    ("freelancer_compliment", "похвалы клиентов"),
    ("freelancer_work", "работы в портфолио фрилансера"),
    ("work", "работы портфолио"),
    ("work_version", "версии работ портфолио"),
    ("work_media", "файлы работы"),
    ("review", "отзывы"),
    ("review_version", "версии отзывов: о ком, оценка, текст, проект"),
    ("skill", "навыки Freelancehunt"),
    ("tag", "теги"),
    ("files", "скачанные файлы: размер, тип, путь"),
    ("file_place", "где лежит скачанный файл: на ПК, ждёт выгрузки или на Google Диске, путь там"),
]


def page():
    return database_page(
        PAGE, "freelancehunt", FH, INTRO, FLOW_SQL, platform_flow("Freelancehunt", "Лента API · чтений за час"),
        ("Новые проекты: только что найдены",
         "Последние проекты, которые нашёл сборщик, свежие сверху: бюджет, сколько ставок уже собрано и заказчик. "
         "Проект открывает его страницу.",
         # The budget up to «150000 UAH»; the employer by the header: the beginning of a login says enough.
         NEW_PROJECTS_SQL, {"Бюджет": fit(85, 57), "Ставок": fit(27, 50), "Заказчик": fit(65)}, "Проект"),
        RHYTHM_SQL, PAUSES_SQL, TABLES, "freelancehunt.sqlite",
        "5s")  # one refresh 1.7-2.2 s
