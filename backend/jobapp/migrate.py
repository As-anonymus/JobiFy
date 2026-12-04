from __future__ import annotations

from sqlalchemy import JSON, Boolean, Engine, inspect, text

from .db import Base


def _default_sql(column) -> str | None:
    """SQL literal for the column's scalar default (None when it has none)."""
    if isinstance(column.type, JSON):
        return "'[]'" if _is_list_default(column) else "'{}'"
    default = column.default
    if default is None or not getattr(default, "is_scalar", False):
        return None
    value = default.arg
    if isinstance(column.type, Boolean) or isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return None


def _is_list_default(column) -> bool:
    default = column.default
    return default is not None and getattr(default, "arg", None) is not None and _calls_to(default, list)


def _calls_to(default, kind: type) -> bool:
    try:
        # SQLAlchemy wraps callables as fn(ctx); the wrapped result is what we want.
        return isinstance(default.arg(None), kind)
    except Exception:
        return False


def ensure_columns(engine: Engine) -> list[str]:
    """Add model columns missing from existing SQLite tables; returns "table.column" names."""
    added: list[str] = []
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in have:
                    continue
                ddl = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {column.type.compile(engine.dialect)}'
                default = _default_sql(column)
                if default is not None:
                    ddl += f" NOT NULL DEFAULT {default}" if not column.nullable else f" DEFAULT {default}"
                conn.execute(text(ddl))
                added.append(f"{table.name}.{column.name}")
    return added
