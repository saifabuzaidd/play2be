"""Multi-dialect database adapter (SQLite default, MySQL/MariaDB and PostgreSQL in production).

``get_connection_factory()`` reads ``DATABASE_URL``:

* ``sqlite:///./data/play2be.db`` (default; relative paths resolve against ``services/backend-api``)
* ``mysql://user:pw@host:3306/db`` or ``mysql+pymysql://...``
* ``postgresql://user:pw@host:5432/db`` (also ``postgres://`` and ``postgresql+psycopg://``)

Driver packages (``pymysql``, ``psycopg``) are imported lazily, so SQLite needs no extra dependency.
All application SQL is written once in portable SQLite-flavoured, parameterised form (``?`` placeholders,
``INSERT OR IGNORE/REPLACE``, ``AUTOINCREMENT``); :func:`translate_sql` rewrites it for the target
dialect. Rows are always mapping-like (``row["col"]`` and ``dict(row)``).
"""
from __future__ import annotations

import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import unquote, urlparse

SERVICE_DIR = Path(__file__).resolve().parents[2]

SQLITE, MYSQL, POSTGRES = "sqlite", "mysql", "postgresql"

# Columns that hold documents / long free text. Every other TEXT column becomes an indexable VARCHAR on MySQL.
LONG_TEXT_COLUMNS = frozenset(
    {
        "document", "report", "payload", "lesson_text", "units", "allowed_objective_types", "landmark_ids",
        "asset_ids", "supported_grades", "notice_ar", "description", "details", "error_message", "note",
    }
)

# Primary keys discovered while translating CREATE TABLE (needed for PostgreSQL INSERT OR REPLACE).
_PK_REGISTRY: dict[str, tuple[str, ...]] = {}
_PK_LOCK = threading.Lock()


class DatabaseConfigError(ValueError):
    """Raised for an unsupported or malformed DATABASE_URL."""


@dataclass(frozen=True)
class DatabaseConfig:
    dialect: str
    url: str
    sqlite_path: Path | None = None
    host: str = ""
    port: int = 0
    user: str = ""
    password: str = ""
    database: str = ""

    @property
    def redacted_url(self) -> str:
        if self.dialect == SQLITE:
            return f"sqlite:///{self.sqlite_path}"
        return f"{self.dialect}://{self.user}:***@{self.host}:{self.port}/{self.database}"


def parse_database_url(url: str | None, *, default_sqlite_path: Path | None = None) -> DatabaseConfig:
    raw = (url or "").strip()
    if not raw:
        path = Path(default_sqlite_path) if default_sqlite_path else SERVICE_DIR / "data" / "play2be.db"
        return DatabaseConfig(SQLITE, f"sqlite:///{path}", sqlite_path=path)
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme == "sqlite":
        location = unquote(raw[len("sqlite:///"):]) if raw.startswith("sqlite:///") else unquote(parsed.path)
        if location == ":memory:":
            return DatabaseConfig(SQLITE, raw, sqlite_path=Path(":memory:"))
        path = Path(location)
        if not path.is_absolute():
            path = (SERVICE_DIR / path).resolve()
        return DatabaseConfig(SQLITE, raw, sqlite_path=path)
    if scheme in {"mysql", "mysql+pymysql", "mariadb"}:
        return DatabaseConfig(
            MYSQL, raw, host=parsed.hostname or "localhost", port=parsed.port or 3306,
            user=unquote(parsed.username or ""), password=unquote(parsed.password or ""),
            database=parsed.path.lstrip("/"),
        )
    if scheme in {"postgresql", "postgres", "postgresql+psycopg", "postgresql+psycopg2"}:
        return DatabaseConfig(
            POSTGRES, raw, host=parsed.hostname or "localhost", port=parsed.port or 5432,
            user=unquote(parsed.username or ""), password=unquote(parsed.password or ""),
            database=parsed.path.lstrip("/"),
        )
    raise DatabaseConfigError(f"unsupported DATABASE_URL scheme: {scheme or '(none)'}")


# --------------------------------------------------------------------------------------------------
# SQL translation
# --------------------------------------------------------------------------------------------------

_STRING_RE = re.compile(r"'(?:[^']|'')*'")


def _outside_strings(sql: str, transform: Callable[[str], str]) -> str:
    """Apply ``transform`` only to the parts of ``sql`` that are not quoted string literals."""
    out: list[str] = []
    last = 0
    for match in _STRING_RE.finditer(sql):
        out.append(transform(sql[last:match.start()]))
        out.append(match.group(0))
        last = match.end()
    out.append(transform(sql[last:]))
    return "".join(out)


def _register_pk(sql: str) -> None:
    for table_match in re.finditer(r"CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\)\s*;?\s*$", sql, re.S | re.I):
        table, body = table_match.group(1), table_match.group(2)
        composite = re.search(r"PRIMARY KEY\s*\(([^)]*)\)", body, re.I)
        if composite:
            columns = tuple(c.strip() for c in composite.group(1).split(","))
        else:
            single = re.search(r"(\w+)\s+\w+(?:\([^)]*\))?\s+PRIMARY KEY", body, re.I)
            columns = (single.group(1),) if single else ()
        if columns:
            with _PK_LOCK:
                _PK_REGISTRY[table.lower()] = columns


def primary_key_of(table: str) -> tuple[str, ...]:
    with _PK_LOCK:
        return _PK_REGISTRY.get(table.lower(), ())


def translate_sql(sql: str, dialect: str) -> str:
    """Rewrite portable SQLite-flavoured SQL for ``dialect`` (identity for SQLite)."""
    if dialect == SQLITE:
        return sql
    text = sql.strip()
    if text.upper().startswith("PRAGMA"):
        return ""
    upper = text.upper()
    if upper.startswith("CREATE TABLE"):
        _register_pk(text)

    def common(chunk: str) -> str:
        chunk = chunk.replace("?", "%s")
        return chunk

    def mysql(chunk: str) -> str:
        chunk = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "BIGINT PRIMARY KEY AUTO_INCREMENT", chunk, flags=re.I)
        chunk = re.sub(r"\bREAL\b", "DOUBLE", chunk, flags=re.I)
        chunk = re.sub(
            r"\b(\w+)(\s+)TEXT\b",
            lambda m: f"{m.group(1)}{m.group(2)}" + ("LONGTEXT" if m.group(1).lower() in LONG_TEXT_COLUMNS else "VARCHAR(255)"),
            chunk,
            flags=re.I,
        )
        chunk = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT IGNORE INTO", chunk, flags=re.I)
        chunk = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "REPLACE INTO", chunk, flags=re.I)
        chunk = re.sub(r"ON\s+CONFLICT\s*\([^)]*\)\s*DO\s+UPDATE\s+SET", "ON DUPLICATE KEY UPDATE", chunk, flags=re.I)
        chunk = re.sub(r"CREATE\s+INDEX\s+IF\s+NOT\s+EXISTS", "CREATE INDEX", chunk, flags=re.I)
        return chunk

    def postgres(chunk: str) -> str:
        chunk = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", chunk, flags=re.I)
        chunk = re.sub(r"\bREAL\b", "DOUBLE PRECISION", chunk, flags=re.I)
        return chunk

    translated = _outside_strings(text, common)
    translated = _outside_strings(translated, mysql if dialect == MYSQL else postgres)
    if dialect == POSTGRES:
        translated = _postgres_conflicts(translated)
    return translated


def _postgres_conflicts(sql: str) -> str:
    ignore = re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO", sql, re.I)
    if ignore:
        sql = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", sql, count=1, flags=re.I)
        return sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    replace = re.match(r"\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*\(([^)]*)\)", sql, re.I)
    if replace:
        table = replace.group(1)
        columns = [c.strip() for c in replace.group(2).split(",")]
        keys = primary_key_of(table)
        if not keys:
            raise DatabaseConfigError(f"no primary key known for {table}; run schema creation before INSERT OR REPLACE")
        updates = ", ".join(f"{c}=EXCLUDED.{c}" for c in columns if c not in keys)
        sql = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", sql, count=1, flags=re.I)
        tail = f" ON CONFLICT ({', '.join(keys)}) " + (f"DO UPDATE SET {updates}" if updates else "DO NOTHING")
        return sql.rstrip().rstrip(";") + tail
    return sql


def split_statements(script: str) -> list[str]:
    """Split a multi-statement script on ``;`` outside string literals."""
    statements: list[str] = []
    buffer: list[str] = []
    in_string = False
    for char in script:
        if char == "'":
            in_string = not in_string
        if char == ";" and not in_string:
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
        else:
            buffer.append(char)
    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements


# --------------------------------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------------------------------

class AdaptedConnection:
    """Thin DB-API wrapper used for MySQL and PostgreSQL; mirrors the sqlite3.Connection surface used by Storage."""

    def __init__(self, raw: Any, dialect: str):
        self._raw = raw
        self.dialect = dialect

    def _cursor(self) -> Any:
        return self._raw.cursor()

    def execute(self, sql: str, args: Iterable[Any] = ()) -> Any:
        translated = translate_sql(sql, self.dialect)
        cursor = self._cursor()
        if not translated:
            return cursor
        cursor.execute(translated, tuple(args))
        return cursor

    def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> Any:
        translated = translate_sql(sql, self.dialect)
        cursor = self._cursor()
        if translated:
            cursor.executemany(translated, [tuple(row) for row in seq])
        return cursor

    def executescript(self, script: str) -> None:
        for statement in split_statements(script):
            try:
                self.execute(statement)
            except Exception as exc:  # duplicate index on MySQL (no CREATE INDEX IF NOT EXISTS)
                if statement.upper().startswith("CREATE INDEX") and _is_duplicate_index(exc):
                    self.rollback()
                    continue
                raise
        self.commit()

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        self._raw.close()


def _is_duplicate_index(exc: Exception) -> bool:
    text = str(exc).lower()
    return "duplicate key name" in text or "already exists" in text or "1061" in text


class ConnectionFactory:
    def __init__(self, config: DatabaseConfig):
        self.config = config
        self.dialect = config.dialect

    def __call__(self) -> Any:
        config = self.config
        if config.dialect == SQLITE:
            assert config.sqlite_path is not None
            if str(config.sqlite_path) != ":memory:":
                config.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(config.sqlite_path), check_same_thread=False, timeout=15)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=15000")
            return conn
        if config.dialect == MYSQL:
            try:
                import pymysql  # type: ignore[import-not-found]
                from pymysql.cursors import DictCursor  # type: ignore[import-not-found]
            except ImportError as exc:
                raise DatabaseConfigError("MySQL requires the 'pymysql' package (pip install pymysql)") from exc
            raw = pymysql.connect(
                host=config.host, port=config.port, user=config.user, password=config.password,
                database=config.database, charset="utf8mb4", cursorclass=DictCursor, autocommit=False,
            )
            return AdaptedConnection(raw, MYSQL)
        try:
            import psycopg  # type: ignore[import-not-found]
            from psycopg.rows import dict_row  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DatabaseConfigError("PostgreSQL requires the 'psycopg' package (pip install 'psycopg[binary]')") from exc
        raw = psycopg.connect(
            host=config.host, port=config.port, user=config.user, password=config.password,
            dbname=config.database, row_factory=dict_row, autocommit=False,
        )
        return AdaptedConnection(raw, POSTGRES)


def get_connection_factory(url: str | None = None, *, default_sqlite_path: Path | None = None) -> ConnectionFactory:
    """Build a connection factory from ``url`` or the ``DATABASE_URL`` environment variable."""
    effective = url if url is not None else os.getenv("DATABASE_URL", "")
    return ConnectionFactory(parse_database_url(effective, default_sqlite_path=default_sqlite_path))


def table_columns(conn: Any, dialect: str, table: str) -> set[str]:
    """Column names of ``table`` for any dialect."""
    if dialect == SQLITE:
        return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if dialect == MYSQL:
        rows = conn.execute(
            "SELECT column_name AS name FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = ?",
            (table,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT column_name AS name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?",
            (table,),
        ).fetchall()
    return {row["name"] for row in rows}


def integrity_errors() -> tuple[type[BaseException], ...]:
    """Integrity-violation exception classes for every importable driver."""
    errors: list[type[BaseException]] = [sqlite3.IntegrityError]
    try:
        import pymysql  # type: ignore[import-not-found]

        errors.append(pymysql.err.IntegrityError)
    except ImportError:
        pass
    try:
        import psycopg  # type: ignore[import-not-found]

        errors.append(psycopg.errors.IntegrityError)
    except ImportError:
        pass
    return tuple(errors)
