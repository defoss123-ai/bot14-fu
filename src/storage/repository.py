from __future__ import annotations

import csv
import json
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import Select, case, func, select
from sqlalchemy.orm import Session

from src.core.dto import ApiCredentialDTO, PairDTO
from src.core.models import ApiCredential, DailyStat, Pair, Setting, Trade
from src.storage.db import DATA_DIR

PAIR_STATUSES = {"STOPPED", "RUNNING", "WAITING_SLOT", "IN_POSITION", "ERROR"}


class DuplicatePairError(Exception):
    pass


@dataclass
class TradeCreate:
    pair_id: int
    mode: str
    exchange: str
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    qty: float
    pnl_usdt: float
    pnl_pct: float
    exit_reason: str
    opened_at: datetime
    closed_at: datetime
    entry_order_id: str | None = None
    tp_order_id: str | None = None
    sl_order_id: str | None = None


def to_pair_dto(pair_orm: Pair) -> PairDTO:
    return PairDTO(
        id=pair_orm.id,
        exchange=pair_orm.exchange,
        symbol=pair_orm.symbol,
        status=pair_orm.status,
        cycle=pair_orm.cycle,
        pnl_usdt=float(pair_orm.pnl_usdt),
        pnl_pct=float(pair_orm.pnl_pct),
        closed_trades=int(pair_orm.closed_trades),
        autostart=bool(pair_orm.autostart),
        config_json=pair_orm.config_json,
    )


def to_api_credential_dto(cred_orm: ApiCredential) -> ApiCredentialDTO:
    return ApiCredentialDTO(
        exchange=cred_orm.exchange,
        api_key_enc=cred_orm.api_key_enc,
        api_secret_enc=cred_orm.api_secret_enc,
        password_enc=cred_orm.password_enc,
        last_test_ok_at=cred_orm.last_test_ok_at,
    )


class Repository:
    def __init__(self, session_factory: Callable[[], Session]):
        self._session_factory = session_factory

    @contextmanager
    def _session(self) -> Session:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def get_all_pairs(self) -> list[PairDTO]:
        with self._session() as session:
            return [to_pair_dto(p) for p in session.scalars(select(Pair).order_by(Pair.id)).all()]

    def list_pairs(self) -> list[PairDTO]:
        return self.get_all_pairs()

    def get_pair_by_id(self, pair_id: int) -> PairDTO | None:
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            return to_pair_dto(pair) if pair else None

    def get_pair(self, pair_id: int) -> PairDTO | None:
        return self.get_pair_by_id(pair_id)

    def add_pair(self, exchange: str, symbol: str) -> PairDTO:
        clean_exchange = exchange.strip().upper()
        clean_symbol = symbol.strip().upper()
        with self._session() as session:
            exists = session.scalars(select(Pair).where(Pair.exchange == clean_exchange, Pair.symbol == clean_symbol)).first()
            if exists:
                raise DuplicatePairError(f"Пара уже существует: {clean_exchange} {clean_symbol}")
            pair = Pair(exchange=clean_exchange, symbol=clean_symbol, status="STOPPED", cycle=0, autostart=False)
            session.add(pair)
            session.flush()
            session.refresh(pair)
            return to_pair_dto(pair)

    def delete_pair(self, pair_id: int) -> None:
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            if pair:
                session.delete(pair)

    def update_pair_status(self, pair_id: int, status: str) -> None:
        if status not in PAIR_STATUSES:
            raise ValueError(f"Неизвестный статус пары: {status}")
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            if not pair:
                return
            pair.status = status
            pair.updated_at = datetime.utcnow()
            session.add(pair)

    def set_pair_status(self, pair_id: int, status: str) -> PairDTO | None:
        self.update_pair_status(pair_id, status)
        return self.get_pair_by_id(pair_id)

    def update_pair_cycle(self, pair_id: int, cycle: int) -> None:
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            if not pair:
                return
            pair.cycle = cycle
            pair.updated_at = datetime.utcnow()
            session.add(pair)

    def reset_unsafe_statuses_to_stopped(self) -> int:
        with self._session() as session:
            pairs = session.scalars(select(Pair).where(Pair.status.in_(["RUNNING", "WAITING_SLOT", "IN_POSITION"]))).all()
            for pair in pairs:
                pair.status = "STOPPED"
                pair.updated_at = datetime.utcnow()
                session.add(pair)
            return len(pairs)

    def stop_all_pairs(self) -> int:
        with self._session() as session:
            pairs = session.scalars(select(Pair).where(Pair.status != "STOPPED")).all()
            for pair in pairs:
                pair.status = "STOPPED"
                pair.updated_at = datetime.utcnow()
                session.add(pair)
            return len(pairs)

    def increment_cycles_for_running(self) -> int:
        with self._session() as session:
            pairs = session.scalars(select(Pair).where(Pair.status == "RUNNING")).all()
            for pair in pairs:
                pair.cycle += 1
                pair.updated_at = datetime.utcnow()
                session.add(pair)
            return len(pairs)

    def set_waiting_slot(self, pair_id: int) -> None:
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            if pair and pair.status == "RUNNING":
                pair.status = "WAITING_SLOT"
                pair.updated_at = datetime.utcnow()
                session.add(pair)

    def mark_in_position(self, pair_id: int) -> None:
        self.update_pair_status(pair_id, "IN_POSITION")

    def mark_error(self, pair_id: int) -> None:
        self.update_pair_status(pair_id, "ERROR")

    def reset_pair_error(self, pair_id: int) -> bool:
        pair = self.get_pair_by_id(pair_id)
        if not pair or pair.status != "ERROR":
            return False
        self.update_pair_status(pair_id, "STOPPED")
        return True

    def get_pairs_by_status(self, statuses: list[str]) -> list[PairDTO]:
        with self._session() as session:
            stmt: Select[tuple[Pair]] = select(Pair).where(Pair.status.in_(statuses)).order_by(Pair.id)
            return [to_pair_dto(p) for p in session.scalars(stmt).all()]

    def list_autostart_pairs(self) -> list[PairDTO]:
        with self._session() as session:
            return [to_pair_dto(p) for p in session.scalars(select(Pair).where(Pair.autostart.is_(True)).order_by(Pair.id)).all()]

    def set_pair_config(self, pair_id: int, config_json: str | None, autostart: bool) -> None:
        with self._session() as session:
            pair = session.get(Pair, pair_id)
            if not pair:
                return
            pair.config_json = config_json
            pair.autostart = autostart
            pair.updated_at = datetime.utcnow()
            session.add(pair)

    def get_pair_config_dict(self, pair_id: int) -> dict | None:
        pair = self.get_pair_by_id(pair_id)
        if not pair or not pair.config_json:
            return None
        try:
            return json.loads(pair.config_json)
        except json.JSONDecodeError:
            return None

    def get_global_defaults(self) -> dict:
        return {
            "timeframe_entry": self.get_setting("entry_timeframe") or "1m",
            "timeframe_context": self.get_setting("context_timeframe") or "15m",
            "strategy": self.get_setting("strategy_name") or "Trend Pullback",
            "direction": self.get_setting("direction") or "BOTH",
            "leverage": self.get_setting_int("leverage", 10),
            "margin_usdt": self.get_setting_float("margin_usdt", 10),
            "tp_margin_pct": self.get_setting_float("tp_margin_pct", 5),
            "sl_margin_pct": self.get_setting_float("sl_margin_pct", 3),
            "break_even_enabled": self.get_setting_bool("break_even_enabled", True),
            "break_even_margin_pct": self.get_setting_float("break_even_trigger_pct", 2),
            "filters": {
                "max_spread_pct": self.get_setting_float("max_spread_pct", 1.0),
                "min_atr_pct": self.get_setting_float("min_atr_pct", 0.05),
                "max_atr_pct": self.get_setting_float("max_atr_pct", 5.0),
                "min_candle_volume": self.get_setting_float("min_candle_volume", 0),
            },
            "entry_order_type": "market",
            "tp_order_type": "limit",
            "paper_live_mode": "DEFAULT",
        }

    def resolve_pair_config(self, pair_id: int) -> dict:
        cfg = self.get_global_defaults()
        pair_cfg = self.get_pair_config_dict(pair_id) or {}
        filters = dict(cfg.get("filters", {}))
        filters.update(pair_cfg.get("filters", {}))
        cfg.update(pair_cfg)
        cfg["filters"] = filters
        return cfg

    def get_setting(self, key: str) -> str | None:
        with self._session() as session:
            row = session.get(Setting, key)
            return row.value if row else None

    def get_setting_int(self, key: str, default: int) -> int:
        try:
            return int(self.get_setting(key) or default)
        except ValueError:
            return default

    def get_setting_float(self, key: str, default: float) -> float:
        try:
            return float(self.get_setting(key) or default)
        except ValueError:
            return default

    def get_setting_bool(self, key: str, default: bool) -> bool:
        value = (self.get_setting(key) or str(default)).strip().lower()
        return value in {"1", "true", "yes", "on"}

    def set_setting(self, key: str, value: str) -> None:
        with self._session() as session:
            row = session.get(Setting, key)
            if row is None:
                row = Setting(key=key, value=value)
            else:
                row.value = value
            session.add(row)

    def ensure_default_settings(self) -> None:
        defaults = {
            "trading_mode": "PAPER",
            "paper_trading_enabled": "true",
            "max_concurrent_positions": "2",
            "entry_timeframe": "1m",
            "context_timeframe": "15m",
            "strategy_name": "Trend Pullback",
            "direction": "BOTH",
            "leverage": "10",
            "margin_usdt": "10",
            "tp_margin_pct": "5",
            "sl_margin_pct": "3",
            "break_even_enabled": "true",
            "break_even_trigger_pct": "2",
            "max_spread_pct": "1.0",
            "min_atr_pct": "0.05",
            "max_atr_pct": "5.0",
            "min_candle_volume": "0",
            "api_test_ttl_minutes": "60",
            "autostart_paper_enabled": "false",
            "autostart_live_enabled": "false",
        }
        with self._session() as session:
            for k, v in defaults.items():
                if session.get(Setting, k) is None:
                    session.add(Setting(key=k, value=v))

    def save_trade_and_update_pair(self, trade: TradeCreate, status_after_close: str = "RUNNING") -> None:
        if status_after_close not in PAIR_STATUSES:
            raise ValueError(f"Неизвестный статус после закрытия: {status_after_close}")

        with self._session() as session:
            trade_row = Trade(
                pair_id=trade.pair_id,
                mode=trade.mode,
                exchange=trade.exchange,
                symbol=trade.symbol,
                side=trade.side,
                entry_price=trade.entry_price,
                exit_price=trade.exit_price,
                qty=trade.qty,
                pnl_usdt=trade.pnl_usdt,
                pnl_pct=trade.pnl_pct,
                exit_reason=trade.exit_reason,
                opened_at=trade.opened_at,
                closed_at=trade.closed_at,
                entry_order_id=trade.entry_order_id,
                tp_order_id=trade.tp_order_id,
                sl_order_id=trade.sl_order_id,
            )
            session.add(trade_row)

            pair = session.get(Pair, trade.pair_id)
            if pair is None:
                return
            pair.status = status_after_close
            pair.pnl_usdt = float(pair.pnl_usdt) + trade.pnl_usdt
            pair.closed_trades = int(pair.closed_trades) + 1
            pair.pnl_pct = (pair.pnl_usdt / (pair.closed_trades * 10.0)) * 100 if pair.closed_trades else 0.0
            pair.updated_at = datetime.utcnow()
            session.add(pair)

            day = trade.closed_at.date()
            daily = session.get(DailyStat, day)
            if daily is None:
                daily = DailyStat(date=day, pnl_usdt=trade.pnl_usdt, trades_count=1, winrate=100.0 if trade.pnl_usdt > 0 else 0.0)
            else:
                daily.pnl_usdt = float(daily.pnl_usdt) + trade.pnl_usdt
                daily.trades_count = int(daily.trades_count) + 1
                wins = session.scalar(
                    select(func.count(Trade.id)).where(
                        Trade.closed_at >= datetime.combine(day, datetime.min.time()),
                        Trade.closed_at <= datetime.combine(day, datetime.max.time()),
                        Trade.pnl_usdt > 0,
                    )
                )
                daily.winrate = (wins / daily.trades_count) * 100 if daily.trades_count else 0.0
            session.add(daily)

    def get_stats_overview(self, mode_filter: str = "ALL") -> dict:
        with self._session() as session:
            stmt = select(
                func.count(Trade.id),
                func.coalesce(func.sum(Trade.pnl_usdt), 0.0),
                func.coalesce(func.sum(case((Trade.pnl_usdt > 0, 1), else_=0)), 0),
                func.coalesce(func.avg(case((Trade.pnl_usdt > 0, Trade.pnl_usdt), else_=None)), 0.0),
                func.coalesce(func.avg(case((Trade.pnl_usdt < 0, Trade.pnl_usdt), else_=None)), 0.0),
                func.coalesce(func.max(Trade.pnl_usdt), 0.0),
                func.coalesce(func.min(Trade.pnl_usdt), 0.0),
            )
            if mode_filter in {"PAPER", "LIVE"}:
                stmt = stmt.where(Trade.mode == mode_filter)
            trades_count, pnl_total, wins, avg_win, avg_loss, max_win, max_loss = session.execute(stmt).one()
            losses = (trades_count or 0) - (wins or 0)
            winrate = ((wins or 0) / trades_count) * 100 if trades_count else 0.0

            gross_profit = session.scalar(
                select(func.coalesce(func.sum(Trade.pnl_usdt), 0.0)).where(Trade.pnl_usdt > 0, Trade.mode == mode_filter)
            ) if mode_filter in {"PAPER", "LIVE"} else session.scalar(select(func.coalesce(func.sum(Trade.pnl_usdt), 0.0)).where(Trade.pnl_usdt > 0))
            gross_loss = session.scalar(
                select(func.coalesce(func.sum(Trade.pnl_usdt), 0.0)).where(Trade.pnl_usdt < 0, Trade.mode == mode_filter)
            ) if mode_filter in {"PAPER", "LIVE"} else session.scalar(select(func.coalesce(func.sum(Trade.pnl_usdt), 0.0)).where(Trade.pnl_usdt < 0))
            profit_factor = abs(gross_profit / gross_loss) if gross_loss else (999.0 if gross_profit else 0.0)

            trades = session.scalars(select(Trade).order_by(Trade.closed_at)).all()
            if mode_filter in {"PAPER", "LIVE"}:
                trades = [t for t in trades if t.mode == mode_filter]

            equity = 0.0
            peak = 0.0
            max_dd = 0.0
            for t in trades:
                equity += t.pnl_usdt
                peak = max(peak, equity)
                dd = peak - equity
                max_dd = max(max_dd, dd)

            return {
                "trades_count": int(trades_count or 0),
                "wins": int(wins or 0),
                "losses": int(losses or 0),
                "winrate": float(winrate),
                "pnl_usdt": float(pnl_total or 0.0),
                "avg_win": float(avg_win or 0.0),
                "avg_loss": float(avg_loss or 0.0),
                "max_win": float(max_win or 0.0),
                "max_loss": float(max_loss or 0.0),
                "profit_factor": float(profit_factor),
                "max_drawdown": float(max_dd),
            }

    def get_daily_stats_table(self) -> list[dict]:
        with self._session() as session:
            rows = session.scalars(select(DailyStat).order_by(DailyStat.date.desc())).all()
            return [
                {
                    "date": row.date.isoformat(),
                    "trades_count": row.trades_count,
                    "pnl_usdt": row.pnl_usdt,
                    "winrate": row.winrate,
                }
                for row in rows
            ]

    def get_pair_stats_table(self, mode_filter: str = "ALL") -> list[dict]:
        with self._session() as session:
            stmt = select(
                Trade.symbol,
                func.count(Trade.id),
                func.coalesce(func.sum(Trade.pnl_usdt), 0.0),
                func.coalesce(func.sum(case((Trade.pnl_usdt > 0, 1), else_=0)), 0),
            )
            if mode_filter in {"PAPER", "LIVE"}:
                stmt = stmt.where(Trade.mode == mode_filter)
            stmt = stmt.group_by(Trade.symbol).order_by(func.sum(Trade.pnl_usdt).desc())
            rows = session.execute(stmt).all()
            result = []
            for symbol, count, pnl, wins in rows:
                winrate = (wins / count) * 100 if count else 0.0
                result.append({"symbol": symbol, "trades_count": int(count), "pnl_usdt": float(pnl), "winrate": float(winrate)})
            return result

    def export_trades_csv(self) -> Path:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / f"trades_export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
        with self._session() as session, path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["mode", "exchange", "symbol", "side", "entry_time", "exit_time", "pnl_usdt", "pnl_pct", "exit_reason"])
            trades = session.scalars(select(Trade).order_by(Trade.closed_at)).all()
            for t in trades:
                writer.writerow([t.mode, t.exchange, t.symbol, t.side, t.opened_at.isoformat(), t.closed_at.isoformat(), t.pnl_usdt, t.pnl_pct, t.exit_reason])
        return path

    def save_api_credentials(self, exchange: str, api_key_enc: str, api_secret_enc: str, password_enc: str | None) -> None:
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            cred = session.get(ApiCredential, clean_exchange)
            if cred is None:
                cred = ApiCredential(exchange=clean_exchange, api_key_enc=api_key_enc, api_secret_enc=api_secret_enc, password_enc=password_enc)
            else:
                cred.api_key_enc = api_key_enc
                cred.api_secret_enc = api_secret_enc
                cred.password_enc = password_enc
                cred.updated_at = datetime.utcnow()
            session.add(cred)

    def mark_api_test_success(self, exchange: str) -> None:
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            cred = session.get(ApiCredential, clean_exchange)
            if cred:
                cred.last_test_ok_at = datetime.utcnow()
                cred.updated_at = datetime.utcnow()
                session.add(cred)

    def api_test_recent_ok(self, exchange: str) -> bool:
        ttl = self.get_setting_int("api_test_ttl_minutes", 60)
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            cred = session.get(ApiCredential, clean_exchange)
            if not cred or not cred.last_test_ok_at:
                return False
            return datetime.utcnow() - cred.last_test_ok_at <= timedelta(minutes=ttl)

    def get_api_credentials(self, exchange: str) -> ApiCredentialDTO | None:
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            cred = session.get(ApiCredential, clean_exchange)
            return to_api_credential_dto(cred) if cred else None

    def has_api_credentials(self, exchange: str) -> bool:
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            return session.get(ApiCredential, clean_exchange) is not None

    def delete_api_credentials(self, exchange: str) -> None:
        clean_exchange = exchange.strip().upper()
        with self._session() as session:
            cred = session.get(ApiCredential, clean_exchange)
            if cred:
                session.delete(cred)
