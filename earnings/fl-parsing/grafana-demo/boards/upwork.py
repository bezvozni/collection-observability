"""«База Upwork»: what the Upwork collector writes into upwork.sqlite."""

from boards.grafana import ds, fit
from boards.platform_db import (FILE_EVENTS, SINCE, DatabasePage, database_page, feed_sql, platform_flow,
                                platform_flow_sql, platform_pauses, queue_errors, queue_reads, read_times, rhythm_sql,
                                version_events, version_times)
from boards.sql import FROM_S, epoch, epoch_real, grouped, iso, rowid_first, rowid_since


UPWORK = ds("upwork")
WHAT = {"head": "свежая выдача", "search": "выдача", "job": "заказ", "media": "файл"}
PAY = ("CASE WHEN {0}.budget_cents IS NOT NULL THEN '$' || printf('%g', {0}.budget_cents / 100.0) || ' фикс'"
       " WHEN {0}.hourly_min_cents IS NOT NULL THEN '$' || printf('%g', {0}.hourly_min_cents / 100.0) ||"
       " CASE WHEN {0}.hourly_max_cents > {0}.hourly_min_cents THEN '–' || printf('%g', {0}.hourly_max_cents / 100.0) ELSE '' END || '/ч'"
       " WHEN {0}.contract_type = 'hourly' THEN 'почасовая' WHEN {0}.contract_type = 'fixed' THEN 'фикс' END")
LAG_MIN = "(julianday({0}.first_seen_at) - julianday({0}.published_at)) * 1440"
CARD_SEARCH = "CASE WHEN {0}.search_url LIKE '%category2_uid%' THEN 'выдача категории' ELSE 'свежая выдача' END"
FEED_SQL = feed_sql([
    version_events("job_version", "job_id", "заказ", "coalesce(v.title, v.job_id)",
                   f"ltrim(coalesce({PAY.format('v')} || ' · ', '') || coalesce('заявок: ' || v.proposals_range, '')"
                   " || CASE v.availability WHEN 'available' THEN '' WHEN 'private' THEN ' · закрыт' ELSE ' · снят' END, ' ·')",
                   "v.url", 25),
    f"""SELECT * FROM (SELECT {epoch_real('c.first_seen_at')}, 'карточка', 'новая', c.title,
    {CARD_SEARCH.format('c')} || ' · стр. ' || c.page || ', место ' || c.position || CASE WHEN c.published_at IS NULL THEN ''
      ELSE ' · нашли через ' || replace(printf('%.1f', {LAG_MIN.format('c')}), '.', ',') || ' мин' END,
    'https://www.upwork.com/jobs/' || c.job_id FROM job_card c ORDER BY c.rowid DESC LIMIT 15)""",
    queue_reads(("head", "search"), WHAT, "CASE x.kind WHEN 'head' THEN 'читается каждые 30 с' ELSE '' END", 4),
    FILE_EVENTS,
    queue_errors(WHAT),
])
PAGE = DatabasePage("upwork-db", "База Upwork", FEED_SQL)
NEW_JOBS_SQL = f"""SELECT {epoch('c.first_seen_at')} AS time, c.title AS "Заказ", {PAY.format('c')} AS "Оплата",
  CASE WHEN c.published_at IS NULL THEN NULL ELSE replace(printf('%.1f', {LAG_MIN.format('c')}), '.', ',') || ' мин' END AS "Нашли через",
  'стр. ' || c.page || ', № ' || c.position AS "Место",
  'https://www.upwork.com/jobs/' || c.job_id AS url
FROM (SELECT rowid AS rid, * FROM job_card ORDER BY rowid DESC LIMIT 40) c
ORDER BY c.rid DESC"""
VERSIONS = [("job_version", "Версии заказов")]
FLOW_SQL = platform_flow_sql(
    ("head",), "опросов свежей выдачи, раз в 30 секунд; новая карточка — страница заказа в очередь",
    [[("head", "свежая выдача")], [("search", "выдачи категорий")], [("job", "страницы заказов")]],
    [[f"'карточек в выдаче +' || {grouped(rowid_since('job_card', 'first_seen_at', SINCE))}"],
     [("job_version", "job_id", "заказы")], []])
RHYTHM_SQL = rhythm_sql(
    [("Новые карточки", f"SELECT {epoch_real('first_seen_at')} AS t FROM job_card "
                        f"WHERE rowid >= {rowid_first('job_card', 'first_seen_at', iso(FROM_S))}"),
     ("Версии заказов", version_times("job_version", iso(FROM_S))),
     ("Страниц прочитано", read_times(iso(FROM_S)))])
PAUSES_SQL = platform_pauses(VERSIONS, "Записей Upwork")
INTRO = """## Upwork: как сборщик ловит новые заказы

Каждые 30 секунд сборщик первым делом открывает **свежую выдачу** Upwork — первую страницу всех заказов, новые сверху. Каждая новая **карточка** ставит в **очередь** страницу заказа, и свободный работник читает её через **шлюз запросов** (он выводит запрос в интернет и проходит защиту сайта). Если последняя карточка страницы тоже новая, сборщик **догоняет** следующей страницей; так же он обходит **выдачи категорий**, первые их страницы — раз в сутки.

Молодой заказ **перечитывается** через четверть своего возраста — не чаще раза в 15 минут и не реже раза в сутки — первые 7 дней, чтобы видеть, как он меняется. В базу `upwork.sqlite` новая версия заказа пишется, только когда он изменился. Ниже — живые записи базы (только чтение), они обновляются вместе со страницей."""
TABLES = [
    ("queue", "очередь сборщика: страница, вид, состояние, последнее чтение, когда читать снова, ошибка"),
    ("job_card", "первая карточка заказа в выдаче: где и на каком месте найден, оплата"),
    ("job", "заказы"),
    ("job_version", "версии заказов: оплата, заявки, заказчик, доступен ли"),
    ("job_skill", "навыки заказа"),
    ("job_allowed_country", "страны, откуда можно откликнуться"),
    ("skill", "навыки Upwork"),
    ("category", "категории Upwork"),
    ("files", "скачанные файлы: размер, тип, путь"),
    ("file_place", "где лежит скачанный файл: на ПК, ждёт выгрузки или на Google Диске, путь там"),
]


def page():
    return database_page(
        PAGE, "upwork", UPWORK, INTRO, FLOW_SQL, platform_flow("Upwork", "Свежая выдача · опросов за час"),
        ("Новые заказы: только что найдены",
         "Последние заказы, которые сборщик нашёл, свежие сверху. «Нашли через» — сколько минут прошло от "
         "публикации на Upwork до находки; «Место» — страница выдачи и место на ней. Заказ открывает его страницу.",
         # Pay up to «$10000 фикс», «Нашли через» up to «99999,9 мин», «Место» up to «стр. 12, № 50».
         NEW_JOBS_SQL, {"Оплата": fit(89, 51), "Нашли через": fit(89, 92), "Место": fit(92, 45)}, "Заказ"),
        RHYTHM_SQL, PAUSES_SQL, TABLES, "upwork.sqlite",
        "1s")  # one refresh 0.4-0.6 s
