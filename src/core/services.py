from __future__ import annotations

from sqlalchemy import text

from src.core.models import Base
from src.storage.db import SessionLocal, ensure_data_dir, engine
from src.storage.repository import Repository


def _safe_migrations() -> None:
    with engine.begin() as conn:
        pair_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(pairs)"))]
        if "config_json" not in pair_cols:
            conn.execute(text("ALTER TABLE pairs ADD COLUMN config_json TEXT"))
        if "autostart" not in pair_cols:
            conn.execute(text("ALTER TABLE pairs ADD COLUMN autostart BOOLEAN DEFAULT 0"))

        api_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(api_credentials)"))]
        if "last_test_ok_at" not in api_cols:
            conn.execute(text("ALTER TABLE api_credentials ADD COLUMN last_test_ok_at DATETIME"))

        trade_cols = [row[1] for row in conn.execute(text("PRAGMA table_info(trades)"))]
        if trade_cols:
            if "mode" not in trade_cols:
                conn.execute(text("ALTER TABLE trades ADD COLUMN mode VARCHAR(16) DEFAULT 'PAPER'"))
            for col in ["entry_order_id", "tp_order_id", "sl_order_id"]:
                if col not in trade_cols:
                    conn.execute(text(f"ALTER TABLE trades ADD COLUMN {col} VARCHAR(128)"))


def init_storage() -> Repository:
    ensure_data_dir()
    Base.metadata.create_all(bind=engine)
    _safe_migrations()
    repository = Repository(SessionLocal)
    repository.ensure_default_settings()
    reset_count = repository.reset_unsafe_statuses_to_stopped()
    if reset_count > 0:
        import logging

        logging.getLogger(__name__).info("После перезапуска пары переведены в STOPPED для безопасности. Кол-во: %s", reset_count)
    return repository
