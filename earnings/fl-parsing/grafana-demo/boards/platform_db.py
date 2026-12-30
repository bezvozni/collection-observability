"""The database page of a platform (D-047, D-050): live scheme, feed, rhythm and dictionary of its tables.

Each platform database is drawn as its collector's live process, by the rules of the Trends page (DASHBOARDS.md,
«Как оформлять страницы»). The plugin's SQLite is 10-80 times slower than sqlite3 and the PC runs at full load,
so a panel reads at most a few thousand rows:
- versions of a time range: a binary search over version_id (rowid_first, 17 lookups instead of a scan);
- the newest versions: the last version_ids; whether a version is a record's first: its key index;
- the queue (one row a page, no time index) is scanned once a panel (D-050).
"""

from typing import NamedTuple

from boards.canvas import FLOW_MUTED, STATE_COLORS, canvas_root, flow_arrow, flow_node, flow_text, next_arrow
from boards.grafana import (CLOCK_PX, PAUSE_TEXT, TIME_PX, Board, annotation, dashboard, fit, panel, target, ts_options,
                            value_colors)
from boards.nav import LINKS
from boards.platforms import PAUSE_COLOR, PAUSED, STALL_SECONDS
from boards.sql import (FROM_S, K, NBSP, NOW, buckets, dated, duration_sql, epoch_real, grouped, iso, link_path, rowid_first,
                        rowid_since, size_text)


class DatabasePage(NamedTuple):
    """A platform database page: its uid and title, and the feed «Сейчас» shows too."""
    uid: str
    title: str
    feed: str


HOUR = f"k(now, since) AS (SELECT n, {iso('n - 3600')} FROM (SELECT {NOW} AS n))"
SINCE = "(SELECT since FROM k)"


def flow_state(last):
    """идёт / стоит by the epoch of the last write; colours the arrows and the gateway block."""
    return (f"CASE WHEN {last} IS NULL THEN 'нет данных' WHEN {K} - {last} <= {STALL_SECONDS} THEN 'идёт' "
            f"ELSE 'стоит' END")


def ago(epoch_sql):
    return f"{duration_sql(f'{K} - {epoch_sql}')} || ' назад'"


def pauses_sql(times, what):
    """Region annotations: gaps of `times` (a SELECT of epoch seconds t) of STALL_SECONDS seconds or more."""
    return (f"WITH s AS (SELECT DISTINCT CAST(t AS INTEGER) AS e FROM ({times})),\n"
            f"g AS (SELECT lag(e) OVER (ORDER BY e) AS a, e AS z FROM s)\n"
            f"SELECT a AS time, z AS timeEnd, '{what} не было ' || {duration_sql('z - a')} AS text FROM g\n"
            f"WHERE z - a >= {STALL_SECONDS} AND z >= {FROM_S}\n"
            f"UNION ALL\n"
            f"SELECT max(e) AS time, {NOW} AS timeEnd, '{what} нет уже ' || {duration_sql(f'{NOW} - max(e)')} AS text FROM s\n"
            f"HAVING {NOW} - max(e) >= {STALL_SECONDS}")


def rhythm_sql(sources):
    """Events a kind per 5 minutes, zero-filled: sources are (column title, SELECT of epoch seconds t)."""
    union = "\n  UNION ALL ".join(f"SELECT {i} AS kind, t FROM ({sql})" for i, (_, sql) in enumerate(sources))
    cols = ", ".join(f"coalesce(sum(CASE WHEN c.kind = {i} THEN c.n END), 0) AS \"{title}\""
                     for i, (title, _) in enumerate(sources))
    return (f"WITH RECURSIVE {buckets(300)},\n"
            f"r(kind, t) AS (\n  {union}),\n"
            f"c AS (SELECT kind, CAST(t AS INTEGER) / 300 * 300 AS time, count(*) AS n FROM r GROUP BY 1, 2)\n"
            f"SELECT b.time AS time, {cols}\nFROM b LEFT JOIN c USING(time) GROUP BY b.time ORDER BY 1")


def feed_sql(events, rows=60):
    """The feed of a platform page: events (at epoch, what, state, name, detail, url), newest first."""
    return (f"WITH k(now) AS (SELECT {NOW}),\nev(at, what, state, name, detail, url) AS (\n  "
            + "\n  UNION ALL\n  ".join(events) +
            f")\nSELECT CAST(at AS INTEGER) AS time, what AS \"Что\",\n"
            "  state AS \"Запись\", name AS \"Название\", detail AS \"Подробно\", url\n"
            f"FROM ev, k ORDER BY at DESC LIMIT {rows}")


# The collectors' relational databases (results.py LAYOUT 6, 07.12.2026, D-050)
# Every record kind X has an entity table X (its key, first_seen_at, last_seen_at, current_version_id) and
# a table of versions X_version, written only when the record changed. version_id is the rowid and grows
# with observed_at, so the versions of a time range are a rowid range (rowid_first) and the newest ones the
# last rowids: no time index is needed. The queue holds every page once, with its last reading (done_at);
# a failure sets ready_at = failure + results.RETRY_PAUSES[attempt] (RETRY_PAUSE), also for a page given
# up ('failed') or gone from the site ('gone', HTTP 404/410). A worker takes a page by moving its ready_at
# on by IN_WORK, with no state of its own. Money is in cents.
RETRY_PAUSE = ("CASE min(max(x.attempts, 1), 5) WHEN 1 THEN 60 WHEN 2 THEN 300 WHEN 3 THEN 1800 WHEN 4 THEN 7200 "
               "ELSE 86400 END")  # results.RETRY_PAUSES: the failure happened this long before ready_at


def versions_since(table, since):
    """The versions (alias v) of `table` observed since `since` (ISO SQL): a rowid range, no scan."""
    return f"{table} v WHERE v.version_id >= {rowid_first(table, 'observed_at', since)}"


def first_version(table, key):
    """A version v is the first of its record: the index (key, observed_at) of every version table (layout 6)
    finds an older one or not."""
    return f"NOT EXISTS (SELECT 1 FROM {table} o WHERE o.{key} = v.{key} AND o.version_id < v.version_id)"


def version_events(table, key, what, name, detail, url, n):
    """Feed rows of the n newest versions of a table: «новая» for a record's first version, else «изменена»."""
    return (f"SELECT * FROM (SELECT {epoch_real('v.observed_at')}, '{what}', CASE WHEN {first_version(table, key)} "
            f"THEN 'новая' ELSE 'изменена' END,\n    {name}, {detail}, {url}\n"
            f"    FROM {table} v ORDER BY v.version_id DESC LIMIT {n})")


def kind_label(labels, col="x.kind"):
    return "CASE " + col + " " + " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in labels.items()) + f" ELSE {col} END"


def queue_errors(labels, n=8):
    """Feed rows of the pages that failed last: waiting for a retry, given up (failed) or gone from the site."""
    return (f"SELECT * FROM (SELECT x.ready_at - {RETRY_PAUSE} AS at, {kind_label(labels)},\n"
            f"    CASE WHEN x.status = 'gone' THEN 'снята' ELSE 'ошибка' END, {link_path('x.url')},\n"
            f"    coalesce(x.error, 'ошибка') || CASE WHEN x.status = 'gone' THEN ' · страницы больше нет на сайте'\n"
            f"      WHEN x.status = 'failed' THEN ' · брошена после попытки ' || x.attempts\n"
            f"      ELSE ' · попытка ' || x.attempts || ' · повтор через ' || {duration_sql(f'x.ready_at - {K}')} END, x.url\n"
            f"    FROM queue x WHERE x.status <> 'done' AND x.error IS NOT NULL ORDER BY at DESC LIMIT {n})")


def queue_reads(kinds, labels, detail, n):
    """Feed rows of the last readings of the queue pages of `kinds` (a search, an API feed)."""
    marks = ", ".join(f"'{k}'" for k in kinds)
    return (f"SELECT * FROM (SELECT {epoch_real('x.done_at')}, {kind_label(labels)}, 'прочитана', {link_path('x.url')}, {detail}, x.url\n"
            f"    FROM queue x WHERE x.kind IN ({marks}) AND x.done_at IS NOT NULL ORDER BY x.done_at DESC LIMIT {n})")


FILE_EVENTS = (f"SELECT * FROM (SELECT {epoch_real('f.downloaded_at')}, 'файл', 'новая', CASE WHEN f.content_type LIKE 'video/%' "
               f"THEN 'видео' WHEN f.content_type LIKE 'image/%' THEN 'картинка' ELSE f.content_type END,\n"
               f"    {size_text('f.bytes')}, f.url FROM files f ORDER BY f.downloaded_at DESC LIMIT 6)")


def cents(c, unit="$"):
    """Cents as money text, or NULL: printf('%g', NULL) would print 0."""
    return f"CASE WHEN {c} IS NULL THEN NULL ELSE '{unit}' || printf('%g', {c} / 100.0) END"


def money(c, currency):
    return f"CASE WHEN {c} IS NULL THEN NULL ELSE printf('%g', {c} / 100.0) || coalesce(' ' || {currency}, '') END"


def version_times(table, since):
    return f"SELECT {epoch_real('v.observed_at')} AS t FROM {versions_since(table, since)}"


def read_times(since):
    """Epoch seconds of the last reading of every page read since `since` (ISO SQL)."""
    return f"SELECT {epoch_real('done_at')} AS t FROM queue WHERE done_at >= {since}"


def file_times(since):
    return f"SELECT {epoch_real('downloaded_at')} AS t FROM files WHERE downloaded_at >= {since}"


def platform_rhythm(versions):
    """«Сколько успевает»: versions a kind per 5 minutes and the pages whose last reading falls there."""
    return rhythm_sql([(title, version_times(table, iso(FROM_S))) for table, title in versions]
                      + [("Страниц прочитано", read_times(iso(FROM_S)))])


def platform_pauses(versions, what):
    since = iso(f"{FROM_S} - 3600")
    return pauses_sql(" UNION ALL ".join([version_times(table, since) for table, _ in versions]
                                         + [read_times(since), file_times(since)]), what)


def platform_flow_sql(seeds, seed_note, reads, news):
    """The live scheme's numbers from the queue (one pass), the versions of the last hour and the files.

    seeds: queue kinds that start the path; reads: three lines of (queue kind, label) of the pages read in
    the hour; news: three lines of (version table, key, label) of the records new and changed in the hour,
    or of SQL text."""
    def q(col, kinds=None):
        where = f" WHERE kind IN ({', '.join(repr(k) for k in kinds)})" if kinds else ""
        return f"(SELECT coalesce(sum({col}), 0) FROM q{where})"

    def read_line(line):
        return " || ' · ' || ".join(f"'{label} ' || {grouped(q('read', [kind]))}" for kind, label in line)

    # New records: entity rows first seen in the hour (a narrow table); versions: a rowid range, counted
    # without reading it, as version_id has no gaps. Reading the versions of the hour would read their text
    # (bids: 4 800 pages of 6 200, D-050).
    tables = [item[0] for line in news for item in line if not isinstance(item, str)]
    counts = ",\n  ".join(f"{rowid_since(t, 'observed_at', SINCE)} AS {t}_all,\n"
                          f"  (SELECT count(*) FROM {t[:-len('_version')]} WHERE first_seen_at >= {SINCE}) AS {t}_new"
                          for t in tables)

    def new_item(item):
        if isinstance(item, str):
            return item
        t, _, label = item
        return f"'{label} +' || {grouped(f'n.{t}_new')} || ', версий ' || {grouped(f'n.{t}_all')}"

    def new_line(line):
        return " || ' · ' || ".join(new_item(item) for item in line) or f"'{NBSP}'"  # Canvas writes «No data» for an empty text

    last = epoch_real("(SELECT max(last) FROM q)")
    return f"""WITH {HOUR},
q AS MATERIALIZED (SELECT kind, sum(done_at >= {SINCE}) AS read, sum(status IN ('pending', 'done') AND ready_at <= {K}) AS ready,
  sum(status = 'done' AND ready_at <= {K}) AS due, sum(status = 'pending' AND attempts > 0) AS retry,
  sum(status = 'failed') AS failed, sum(status = 'gone') AS gone, sum(added_at >= {SINCE}) AS added, max(done_at) AS last FROM queue GROUP BY kind),
n AS (SELECT
  {counts}),
f AS (SELECT count(*) AS n, coalesce(sum(bytes), 0) AS bytes FROM files WHERE downloaded_at >= {SINCE})
SELECT
  {grouped(q('read', seeds))} AS seed,
  '{seed_note}' AS seed_note,
  {grouped(q('ready'))} AS ready,
  'страниц ждут чтения · из них перечитать: ' || {grouped(q('due'))} || ' · ждут повтора после ошибки: ' || {grouped(q('retry'))} AS queue_note,
  {flow_state(last)} AS gateway,
  CASE WHEN {last} IS NULL THEN 'страниц ещё не читали' ELSE 'последняя страница ' || {ago(last)} END
    || ' · брошено страниц: ' || {grouped(q('failed'))} || ' · снято с сайта: ' || {grouped(q('gone'))} AS gateway_note,
  {read_line(reads[0])} AS read_1,
  {read_line(reads[1])} AS read_2,
  {read_line(reads[2])} AS read_3,
  {new_line(news[0])} AS new_1,
  {new_line(news[1])} AS new_2,
  {new_line(news[2])} AS new_3,
  '+' || {grouped(q('added'))} AS links,
  'ссылок встало в очередь за час: всё, что нашлось на прочитанных страницах впервые' AS links_note,
  {grouped('f.n')} AS media,
  CASE WHEN f.n = 0 THEN 'файлов за час не скачано' ELSE {size_text('f.bytes')} || ' скачано за час: картинки, видео и вложения' END AS media_note,
  {flow_state(last)} AS flow
FROM k, n, f"""


# The two lower blocks of the scheme.
BOTTOM_LEFT = (20.5, 62, 38, 34)
BOTTOM_RIGHT = (61.5, 62, 38, 34)


def platform_flow(platform, seed_title):
    """seed -> queue -> gateway -> pages -> database; pages -> files; pages -> new links -> queue."""
    b = boxes5()
    el = []
    el += flow_node("seed", b[0], "grey", seed_title, "seed", "seed_note", arrows=[next_arrow("queue")])
    el += flow_node("queue", b[1], "blue", "Очередь ссылок", "ready", "queue_note", arrows=[next_arrow("gateway")])
    el += flow_node("gateway", b[2], "purple", "Шлюз запросов", "gateway", "gateway_note",
                    value_color_field="gateway", arrows=[next_arrow("pages")])
    el += flow_node("pages", b[3], "green", "Страниц прочитано за час", lines=("read_1", "read_2", "read_3"),
                    arrows=[next_arrow("db"), flow_arrow("media", (0.2, -1), (-0.5, 1)),
                            flow_arrow("links", (-0.6, -1), (1, 0))])
    el += flow_node("db", b[4], "green", "Новое в базе за час", lines=("new_1", "new_2", "new_3"))
    el += flow_node("links", BOTTOM_LEFT, "blue", "Новые ссылки встают в очередь", "links", "links_note",
                    arrows=[flow_arrow("queue", (-0.5, 1), (0, -1))])
    el += flow_node("media", BOTTOM_RIGHT, "green", "Файлы · за час", "media", "media_note")
    el.append(legend("Стрелки — путь ссылки от источника до базы.", "страниц не читали"))
    return canvas_root(f"Схема сбора {platform}", el)


def boxes5():
    return [(0.5 + 20 * i, 6, 19, 46) for i in range(5)]


def legend(path, stalled):
    return flow_text("легенда", (0.5, 62, 17, 34),
                     f"{path} Бегущий пунктир зелёный: сбор идёт; красный: {stalled} дольше {STALL_SECONDS // 60} минут.",
                     13, FLOW_MUTED)


LAYOUT = 8  # the collectors' storage LAYOUT the platform pages are written for (D-050; 8 since 14.12.2026, issue #19)


# Where the downloaded files are (fl-curiosity ADR-0018, layout 8): a row of file_place per content once the
# collector in cloud mode placed it; no row means the file is still only on the PC. Both tables grow with every
# file, so the panel sits in a collapsed row and reads them only when opened, like the dictionary.
FILES_SQL = f"""WITH p AS (SELECT location, count(*) AS n, sum(bytes) AS b, max(placed_at) AS t FROM file_place GROUP BY location),
a AS (SELECT count(DISTINCT sha256) AS n FROM files)
SELECT 1 AS ord, 'на диске ПК' AS "Где", (SELECT n FROM a) - coalesce((SELECT sum(n) FROM p WHERE location <> 'local'), 0) AS n,
  NULL AS b, NULL AS time
UNION ALL SELECT 2, 'ждёт выгрузки', coalesce((SELECT n FROM p WHERE location = 'outbox'), 0),
  (SELECT b FROM p WHERE location = 'outbox'), (SELECT {epoch_real('t')} FROM p WHERE location = 'outbox')
UNION ALL SELECT 3, 'на Google Диске', coalesce((SELECT n FROM p WHERE location = 'cloud'), 0),
  (SELECT b FROM p WHERE location = 'cloud'), (SELECT {epoch_real('t')} FROM p WHERE location = 'cloud')
ORDER BY ord"""


def tables_sql(tables):
    """The dictionary: what a table keeps and its rows, after the layout version of the database: the
    pages are written for LAYOUT, another one means the collectors changed their tables."""
    return (f"SELECT -1 AS ord, 'user_version' AS \"Таблица\", 'версия раскладки базы; страница сделана под "
            f"{LAYOUT}' AS \"Что хранит\", (SELECT user_version FROM pragma_user_version) AS \"Строк\"\nUNION ALL "
            + "\nUNION ALL ".join(f"SELECT {i}, '{name}', '{what}', (SELECT count(*) FROM {name})"
                                  for i, (name, what) in enumerate(tables)) + "\nORDER BY ord")


WHAT_COLORS = {"выдача": "purple", "свежая выдача": "purple", "каталог": "purple", "лента API": "purple",
               "карточка": "purple", "гиг": "green", "заказ": "green", "проект": "green", "страница проекта": "green",
               "продавец": "blue", "фрилансер": "blue", "заказчик": "blue", "отзыв": "yellow", "отзывы": "yellow",
               "ставка": "yellow", "портфолио": "orange", "работа": "orange", "файл": "#8e8e8e"}
RECORD_COLORS = {"новая": "green", "изменена": "blue", "прочитана": "text", "ошибка": "red", "снята": "purple"}
FEED_STATES = ("«Запись»: новая — такого в базе ещё не было; изменена — появилась новая версия известной записи; "
               "прочитана — выдача или лента прочитана снова; ошибка — страница не прочиталась: сборщик повторит "
               "или бросил её; снята — сайт ответил 404 или 410, страницы больше нет.")

# The longest «Что» of a platform's feed: «портфолио» on Fiverr, «свежая выдача» on Upwork, «страница проекта»
# on Freelancehunt; the longest «Запись» is «прочитана».
WHAT_PX = {"fiverr": 76, "upwork": 108, "freelancehunt": 126}
RECORD_PX = 74


def feed_panel(title, description, datasource, sql, platform, compact=False, **extra):
    """The feed table of a platform: time, what, record, name (opens the page on the site) and detail. In full
    on its database page, with filters; compact on «Сейчас», a third of the width, without the detail. Short
    columns fit their longest value, the name and the detail share the rest (D-061)."""
    filterable = not compact

    def colored(width, colors):
        return [{"id": "custom.width", "value": width}, {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                {"id": "mappings", "value": value_colors(colors)}]

    columns = {"time": [{"id": "custom.hidden", "value": True}],
               "Когда": [{"id": "custom.width", "value": fit(TIME_PX, 46, filterable=filterable)}],
               "Что": colored(fit(WHAT_PX[platform], 26, filterable=filterable), WHAT_COLORS),
               "Запись": colored(fit(RECORD_PX, 50, filterable=filterable), RECORD_COLORS),
               "Название": [{"id": "custom.minWidth", "value": fit(67, filterable=filterable)},
                            {"id": "links", "value": [{"title": "Открыть", "url": "${__data.fields.url}",
                                                       "targetBlank": True}]}],
               "Подробно": ([{"id": "custom.hidden", "value": True}] if compact
                            else [{"id": "custom.minWidth", "value": fit(71, filterable=True)}]),
               "url": [{"id": "custom.hidden", "value": True}]}
    return panel(
        "table", title, description, [target("A", datasource, dated(sql, "%H:%M:%S"))], datasource,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True,
                             "filterable": filterable}},
        overrides=[{"matcher": {"id": "byName", "options": name}, "properties": props} for name, props in columns.items()],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}, **extra)


def database_page(page, platform, datasource, intro, flow_sql, flow, fresh, rhythm, pauses, tables, db_file,
                  refresh):
    """A platform database page by the rules of D-045: intro, live scheme, feed and fresh items, rhythm, dictionary.
    `fresh` is (title, description, SQL, column widths, the column that opens the page) of the panel beside
    the feed."""
    d = Board()
    # 7 rows: the text fits without its own scroll from a 1280 px window with the menu docked (measured).
    paused = platform in PAUSED
    d.add(panel("text", "", "", [], None, options={
        "mode": "markdown", "content": f"{PAUSE_TEXT}\n\n{intro}" if paused else intro}, transparent=True),
          24, 8 if paused else 7, newline=True)
    states = value_colors(STATE_COLORS)
    if paused:
        states[0]["options"]["стоит"].update(text="на паузе", color=PAUSE_COLOR)
    d.add(panel(
        "canvas", "Как идёт сбор: живая схема",
        "Путь данных от площадки до базы. Числа — из базы сборщика за последний час, обновляются вместе со "
        f"страницей. Цвет стрелок и блока шлюза — состояние потока: «идёт» — запись была за последние {STALL_SECONDS // 60} "
        "минут, «стоит» — дольше; «на паузе» — сбор остановили намеренно.",
        [target("A", datasource, flow_sql, time_cols=())], datasource,
        defaults={"mappings": states}, options=flow), 24, 12, newline=True)

    d.row("Прямо сейчас")
    d.add(feed_panel("Что сборщик делает прямо сейчас",
                     f"Последние записи базы вперемешку, свежие сверху. {FEED_STATES} Название открывает страницу "
                     "на площадке.", datasource, page.feed, platform), 14, 15)
    fresh_title, fresh_description, fresh_sql, widths, name = fresh
    d.add(panel(
        "table", fresh_title, fresh_description, [target("A", datasource, dated(fresh_sql, "%H:%M"))], datasource,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}, "inspect": True}},
        overrides=[{"matcher": {"id": "byName", "options": "time"},
                    "properties": [{"id": "custom.hidden", "value": True}]},
                   {"matcher": {"id": "byName", "options": "Когда"},
                    "properties": [{"id": "custom.width", "value": fit(CLOCK_PX, 41)}]},
                   {"matcher": {"id": "byName", "options": "url"}, "properties": [{"id": "custom.hidden", "value": True}]},
                   {"matcher": {"id": "byName", "options": name}, "properties": [
                       {"id": "custom.minWidth", "value": 100}, {"id": "links", "value": [
                       {"title": "Открыть", "url": "${__data.fields.url}", "targetBlank": True}]}]}]
        + [{"matcher": {"id": "byName", "options": column}, "properties": [{"id": "custom.width", "value": width}]}
           for column, width in widths.items()],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}), 10, 15, x=14, newline=True)

    d.row("Ритм")
    rhythm_panel = d.add(panel(
        "timeseries", "Сколько успевает за каждые 5 минут",
        "Записи за каждые 5 минут выбранного периода по видам. Ровная линия — сбор идёт; провал до нуля — сбор "
        f"стоял; промежутки без записей дольше {STALL_SECONDS // 60} минут отмечены цветной полосой с подписью.",
        [target("A", datasource, rhythm)], datasource,
        defaults={"unit": "short", "min": 0, "decimals": 0,
                  "custom": {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 10, "showPoints": "never",
                             "lineInterpolation": "smooth"}},
        options=ts_options(("sum", "max", "lastNotNull"))), 24, 9, newline=True)

    d.row("Файлы: на ПК и на Google Диске", collapsed=True)
    d.add(panel(
        "table", "Где лежат скачанные файлы",
        "Скачанные картинки, видео и вложения по месту, один файл на содержимое. В режиме медиа cloud сборщик раз в "
        "час перекладывает файлы старше 15 минут в папку выгрузки («ждёт выгрузки») и переносит их rclone на Google "
        "Диск; «Последний» — когда файл последним попал туда. Объём файлов на ПК не считается: это дорого для "
        "страницы. Ошибки выгрузки — в журнале сборщика (Logs Drilldown, сервис parser-площадка, «offload "
        "failed»). Только чтение.",
        [target("A", datasource, FILES_SQL)], datasource,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}}},
        overrides=[{"matcher": {"id": "byName", "options": "ord"},
                    "properties": [{"id": "custom.hidden", "value": True}]},
                   {"matcher": {"id": "byName", "options": "n"},
                    "properties": [{"id": "displayName", "value": "Файлов"}, {"id": "unit", "value": "locale"}]},
                   {"matcher": {"id": "byName", "options": "b"},
                    "properties": [{"id": "displayName", "value": "Объём"}, {"id": "unit", "value": "bytes"},
                                   {"id": "noValue", "value": "—"}]},
                   {"matcher": {"id": "byName", "options": "time"},
                    "properties": [{"id": "displayName", "value": "Последний"},
                                   {"id": "unit", "value": "time:DD.MM HH:mm"}, {"id": "noValue", "value": "—"}]}],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}), 24, 6, newline=True)

    d.row("Словарь базы", collapsed=True)
    d.add(panel(
        "table", f"Таблицы {db_file}",
        f"Что лежит в базе сборщика и сколько строк сейчас. Первая строка — версия раскладки базы: страница "
        f"сделана под {LAYOUT}, другая значит, что сборщики поменяли таблицы. Только чтение.",
        [target("A", datasource, tables_sql(tables), time_cols=())], datasource,
        defaults={"custom": {"align": "auto", "cellOptions": {"type": "auto"}}, "unit": "locale"},
        overrides=[{"matcher": {"id": "byName", "options": "ord"},
                    "properties": [{"id": "custom.hidden", "value": True}]},
                   {"matcher": {"id": "byName", "options": "Таблица"}, "properties": [{"id": "custom.width", "value": 220}]},
                   {"matcher": {"id": "byName", "options": "Строк"}, "properties": [{"id": "custom.width", "value": 120}]}],
        options={"showHeader": True, "cellHeight": "sm", "footer": {"show": False}}), 24, 12, newline=True)

    annotations = [annotation("Сбор стоял", datasource, pauses, "orange", panels=[rhythm_panel["id"]])]
    return dashboard(page.uid, page.title, f"Сбор {page.title.split()[-1]} по живой базе сборщика: схема, что пишется сейчас, ритм, "
                     "словарь таблиц. Только чтение (D-047, D-050).", d, [], annotations, "6h", LINKS,
                     period=True, refresh=refresh)
