"""«Базы» (D-033): the newest rows of any table of a platform database, new or changed."""

from boards.grafana import SQLITE, Board, dashboard, panel, target, ts_options
from boards.nav import LINKS
from boards.sql import FROM_S, MINUTE_EPOCH, buckets, iso


PLATFORM_VAR = {"type": SQLITE, "uid": "${platform}"}

# «Базы» (D-033). Variables: table -> tcol (its time column) -> cols, what (SQL text built from
# pragma_table_info of the chosen table and pasted raw into the panel query).
TIME_COLS = ("first_seen_at", "observed_at", "added_at", "downloaded_at")
TCOL_VAR_SQL = (
    "SELECT name FROM pragma_table_info('${table}') WHERE name IN ("
    + ",".join(f"'{c}'" for c in TIME_COLS) + ")\nORDER BY CASE name "
    + " ".join(f"WHEN '{c}' THEN {i}" for i, c in enumerate(TIME_COLS)) + " END LIMIT 1")

# The threshold subquery reads only the time column; whole rows are read only for the 100 shown.
# «Базы» (D-033): version tables (*_version) first, they hold every saved version of a record (D-050).
DB_TABLE_VAR_SQL = (
    "SELECT m.name FROM sqlite_master m WHERE m.type = 'table' AND EXISTS (\n"
    "  SELECT 1 FROM pragma_table_info(m.name) p WHERE p.name IN ("
    + ",".join(f"'{c}'" for c in TIME_COLS) + "))\n"
    "ORDER BY m.name NOT LIKE '%\\_version' ESCAPE '\\', m.name")

# Text cells up to 2000 characters: whole 20-50 KB JSON records made one refresh of 100 rows
# several megabytes and up to 29 s (upwork jobs); the full record stays one Explore query away.
DB_COLS_VAR_SQL = (
    "SELECT group_concat(CASE WHEN type = 'TEXT' OR type = '' THEN 'substr(t.\"' || name || '\",1,2000) AS \"' || name || '\"'\n"
    "  ELSE 't.\"' || name || '\"' END, ', ') FROM pragma_table_info('${table}')")

# SQL expression «новая» / «изменена» (D-050). A version table X_version keeps the versions of entity X,
# keyed by X's primary key column: a version is «изменена» when an older one of the same record exists.
# Every other table only gets new rows («новая»); its changes are in its version table.
ENTITY_KEY = ("(SELECT name FROM pragma_table_info(substr('${table}', 1, length('${table}') - 8)) WHERE pk = 1)")
DB_WHAT_VAR_SQL = (
    "SELECT CASE WHEN '${table}' LIKE '%\\_version' ESCAPE '\\' AND " + ENTITY_KEY + " IS NOT NULL\n"
    "THEN 'CASE WHEN EXISTS (SELECT 1 FROM \"${table}\" p WHERE p.\"' || " + ENTITY_KEY + " || '\" = t.\"' || "
    + ENTITY_KEY + " || '\"\n  AND p.version_id < t.version_id) THEN ''изменена'' ELSE ''новая'' END'\n"
    "ELSE '''новая''' END")

# The same answer for whole periods: lag() over the record walks its index (key, observed_at) in order,
# one pass instead of a probe per row.
DB_WND_VAR_SQL = (
    "SELECT CASE WHEN '${table}' LIKE '%\\_version' ESCAPE '\\' AND " + ENTITY_KEY + " IS NOT NULL\n"
    "THEN 'CASE WHEN lag(t.version_id) OVER (PARTITION BY t.\"' || " + ENTITY_KEY + " || '\" ORDER BY t.observed_at)"
    " IS NULL THEN ''новая'' ELSE ''изменена'' END'\n"
    "ELSE '''новая''' END")
DB_ROWS_SQL = (
    "SELECT ${what:raw} AS \"Что\", ${cols:raw} FROM \"${table}\" t\n"
    "WHERE t.\"${tcol}\" >= coalesce((SELECT \"${tcol}\" FROM \"${table}\" ORDER BY \"${tcol}\" DESC LIMIT 1 OFFSET 99), '')\n"
    "ORDER BY t.\"${tcol}\" DESC LIMIT 100")
DB_SERIES_SQL = (
    f"WITH RECURSIVE {buckets(600)},\n"
    "c0 AS (SELECT substr(v.t,1,16) AS m, v.w, count(*) AS n\n"
    "  FROM (SELECT t.\"${tcol}\" AS t, ${wnd:raw} AS w FROM \"${table}\" t) v\n"
    f"  WHERE v.t >= {iso(f'({FROM_S}/600)*600')} GROUP BY 1, 2),\n"
    f"c AS (SELECT {MINUTE_EPOCH}/600*600 AS time, w, sum(n) AS n FROM c0 GROUP BY 1, 2)\n"
    "SELECT b.time AS time, coalesce(sum(CASE WHEN c.w = 'новая' THEN c.n END), 0) AS \"новые\",\n"
    "  coalesce(sum(CASE WHEN c.w = 'изменена' THEN c.n END), 0) AS \"изменённые\"\n"
    "FROM b LEFT JOIN c USING(time) GROUP BY b.time ORDER BY 1")


def page():
    d = Board()
    d.add(panel(
        "table", "Новые и изменённые записи «$table», свежие сверху",
        "Последние 100 строк выбранной таблицы прямо из базы, только чтение. «Что»: в таблицах версий "
        "(*_version, каждая сохранённая версия записи) строка — «изменена», если раньше была версия той же "
        "записи; иначе «новая». В таблицах сущностей все строки «новая», их изменения — в соответствующей "
        "таблице версий. Кнопка в ячейке показывает текст ячейки (до 2000 знаков; запись целиком — в Explore), фильтр — в заголовке.",
        [target("A", PLATFORM_VAR, DB_ROWS_SQL, time_cols=())], PLATFORM_VAR,
        defaults={"custom": {"filterable": True, "inspect": True, "align": "auto", "minWidth": 90,
                             "cellOptions": {"type": "auto"}}},
        overrides=[{"matcher": {"id": "byName", "options": "Что"},
                    "properties": [{"id": "custom.width", "value": 90},
                                   {"id": "custom.cellOptions", "value": {"type": "color-text"}},
                                   {"id": "mappings", "value": [{"type": "value", "options": {
                                       "новая": {"color": "green", "index": 0},
                                       "изменена": {"color": "blue", "index": 1}}}]}]},
                   {"matcher": {"id": "byName", "options": "url"},
                    "properties": [{"id": "links", "value": [{"title": "Открыть", "url": "${__value.raw}",
                                                              "targetBlank": True}]}]}],
        options={"showHeader": True, "cellHeight": "sm",
                 "footer": {"show": True, "reducer": ["count"], "countRows": True, "fields": ""}}),
        24, 15, newline=True)
    d.add(panel(
        "timeseries", "Новые и изменённые строки «$table» по 10 минут",
        "Сколько строк таблицы появилось за каждые 10 минут периода, отдельно новые и изменённые.",
        [target("A", PLATFORM_VAR, DB_SERIES_SQL)], PLATFORM_VAR,
        defaults={"unit": "short", "min": 0, "custom": {"drawStyle": "bars", "fillOpacity": 70, "lineWidth": 1,
                                                        "stacking": {"mode": "normal", "group": "A"}}},
        overrides=[{"matcher": {"id": "byName", "options": "новые"},
                    "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "green"}}]},
                   {"matcher": {"id": "byName", "options": "изменённые"},
                    "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "blue"}}]}],
        options=ts_options(("sum", "max"))), 24, 7, newline=True)

    def var(name, label, sql, hide, **extra):
        return {"type": "query", "name": name, "label": label, "datasource": PLATFORM_VAR, "query": sql,
                "definition": sql, "refresh": 1, "sort": 0, "hide": hide, "multi": False, "includeAll": False, **extra}

    variables = [
        {"type": "datasource", "name": "platform", "label": "Площадка", "query": SQLITE,
         "regex": "/^(Freelancehunt|Fiverr|Upwork)$/", "current": {"text": "Upwork", "value": "upwork"},
         "hide": 0, "multi": False, "includeAll": False, "refresh": 1},
        var("table", "Таблица", DB_TABLE_VAR_SQL, 0, current={"text": "job_version", "value": "job_version"}),
        var("tcol", "Столбец времени", TCOL_VAR_SQL, 2),
        var("cols", "Столбцы", DB_COLS_VAR_SQL, 2),
        var("what", "Новая или изменена", DB_WHAT_VAR_SQL, 2),
        var("wnd", "Новая или изменена за период", DB_WND_VAR_SQL, 2),
    ]
    return dashboard("databases", "Базы", "Новые и изменённые записи баз трёх площадок, только чтение (D-033).",
                     d, variables, [], "6h", LINKS, period=True, refresh="1m")
