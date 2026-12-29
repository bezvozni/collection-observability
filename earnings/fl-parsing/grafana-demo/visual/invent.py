"""Invented rows for a database of a known schema: every table of schema/<name>.sql is filled by the names and types
of its columns, so a page may read any of them. Row i of a table is always the same; a foreign key points to a row
that exists. What a page needs exactly (a state, a time, a long name) is given by the caller, column by column."""

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = Path(__file__).resolve().parent / "schema"
ROWS = 40  # of a table the caller says nothing about
PER_PARENT = 3  # rows of a list (skills of a job, media of a gig) per version

WORDS = {
    "title": ("Разработка интернет-магазина с личным кабинетом, оплатой и доставкой по всей стране",
              "Fix a small bug in a checkout form",
              "Senior React/TypeScript developer for a long-term SaaS dashboard project", "Логотип",
              "Telegram-бот для записи клиентов с напоминаниями и оплатой", "Data entry, 200 rows",
              "payment_gateway_integration_module_for_marketplace_v2 refactoring"),
    "name": ("Веб-программирование", "Logo Design", "Дизайн интерфейсов", "AI Apps & Integration", "Видеомонтаж",
             "Data Entry", "Software Architecture & Consulting", "SEO", "Перевод текстов", "Voice Over",
             "Architecture & Interior Design", "Python"),
    "country": ("United States", "Germany", "Ukraine", "India", "Australia", "Brazil", "Canada", "Poland"),
    "currency": ("UAH", "UAH", "USD"),
    "availability": ("available",),
    "content_type": ("image/jpeg", "video/mp4", "image/png"),
    "comment": ("Всё сделано быстро и точно, спасибо! Обязательно обратимся снова с новым большим проектом.", "Ок"),
}
WORDS["client_country"] = WORDS["country"]


def spread(i, low, high):
    """A number of [low, high] that looks random and is the same for the same i."""
    return low + i * 7919 % (high - low + 1)


class Inventor:
    def __init__(self, name, clock, rows=None, columns=None):
        """clock(i, n): epoch seconds of row i of n, growing with i. rows: table -> how many. columns: table ->
        {column: function of i, or a value}."""
        self.sql = (SCHEMA / f"{name}.sql").read_text(encoding="utf-8")
        self.clock, self.rows, self.columns = clock, rows or {}, columns or {}
        db = sqlite3.connect(":memory:")
        db.executescript(self.sql)
        self.tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        # column -> (type, place in the primary key or 0)
        self.info = {t: {r[1]: (r[2], r[5]) for r in db.execute(f"PRAGMA table_info({t})")} for t in self.tables}
        self.keys = {t: sorted((c for c, (_, key) in columns.items() if key), key=lambda c: columns[c][1])
                     for t, columns in self.info.items()}
        unknown = [t for t in {**self.rows, **self.columns} if t not in self.tables]
        unknown += [f"{t}.{c}" for t, given in self.columns.items() if t in self.tables
                    for c in given if c not in self.info[t]]
        if unknown:
            raise ValueError(f"{name}: not in the schema: {', '.join(unknown)}")
        self.parents = {t: {r[3]: (r[2], r[4]) for r in db.execute(f"PRAGMA foreign_key_list({t})")}
                        for t in self.tables}
        self.choices = {}
        for table, body in re.findall(r"CREATE TABLE (\w+)\s*\((.*?)\)(?: WITHOUT ROWID)?;\n", self.sql, re.S):
            for column, values in re.findall(r"CHECK\((\w+) IN \(([^)]*)\)\)", body):
                self.choices[table, column] = [v.strip().strip("'") for v in values.split(",")]

    def count(self, table):
        return self.rows.get(table, ROWS)

    def value(self, table, column, i):
        (kind, key), keys = self.info[table][column], self.keys[table]
        given = self.columns.get(table, {})
        if column in given:
            return given[column](i) if callable(given[column]) else given[column]
        if len(keys) > 1 and key:  # a list: rows of one parent go together
            if column == keys[0]:
                i = (i - 1) // PER_PARENT + 1
            elif column not in self.parents[table] and kind == "INTEGER":
                return (i - 1) % PER_PARENT + 1
        if column in self.parents[table]:
            parent, parent_column = self.parents[table][column]
            if table == f"{parent}_version" and i % 5 == 0:
                i -= 1  # every fifth version is a change of the record before it
            return self.value(parent, parent_column or self.keys[parent][0], (i - 1) % self.count(parent) + 1)
        if (table, column) in self.choices:
            options = self.choices[table, column]
            return options[i % len(options)]
        if column.endswith("_at") and kind in ("TEXT", "REAL"):
            at = self.clock(i, self.count(table))
            return iso(at) if kind == "TEXT" else at
        if kind == "INTEGER":
            if key:
                return i
            if column.endswith("_cents"):
                return 100 * spread(i, 5, 2500)
            return i % 2 if re.match(r"is_|has_", column) else spread(i, 0, 90)
        if kind == "REAL":
            return spread(i, 10, 50) / 10
        if column.endswith("url"):
            return f"https://example.com/{table}/{i}"
        if key and len(keys) == 1:
            return f"{table}_{i}"
        words = WORDS.get(column) or (f"{column} {spread(i, 1, 90)}",)
        return words[i % len(words)]

    def write(self, path):
        db = sqlite3.connect(path)
        db.executescript(self.sql)
        for table in self.tables:
            columns = list(self.info[table])
            db.executemany(f"INSERT INTO {table}({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                           ([self.value(table, c, i) for c in columns] for i in range(1, self.count(table) + 1)))
        db.commit()
        return db


def iso(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
