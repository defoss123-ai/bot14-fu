from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import threading
import time

import ccxt
import pandas as pd

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class MarketSnapshot:
    entry_df: pd.DataFrame
    context_df: pd.DataFrame
    updated_at: datetime


class MarketDataService:
    def __init__(self, interval_sec: int = 45, limit: int = 200) -> None:
        self.interval_sec = max(30, min(interval_sec, 60))
        self.limit = min(limit, 300)
        self._active_pairs: dict[int, tuple[str, str]] = {}
        self._snapshots: dict[int, MarketSnapshot] = {}
        self._clients: dict[str, ccxt.Exchange] = {}
        self._exchange_health: dict[str, str] = {"BINANCE": "WARN", "BYBIT": "WARN", "MEXC": "WARN", "HTX": "WARN"}
        self._last_update: datetime | None = None
        self._failed_pairs: set[int] = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._entry_timeframe = "1m"
        self._context_timeframe = "15m"

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        LOGGER.info("Сервис market data запущен")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=3)
        LOGGER.info("Сервис market data остановлен")

    def set_active_pairs(self, pairs: list[tuple[int, str, str]]) -> None:
        with self._lock:
            self._active_pairs = {pair_id: (exchange, symbol) for pair_id, exchange, symbol in pairs}

    def get_snapshot(self, pair_id: int) -> MarketSnapshot | None:
        with self._lock:
            return self._snapshots.get(pair_id)

    def get_health_snapshot(self) -> dict:
        with self._lock:
            return {
                "exchange_health": dict(self._exchange_health),
                "last_update": self._last_update,
            }

    def pop_failed_pairs(self) -> list[int]:
        with self._lock:
            failed = list(self._failed_pairs)
            self._failed_pairs.clear()
            return failed

    def set_timeframes(self, entry_timeframe: str, context_timeframe: str) -> None:
        with self._lock:
            self._entry_timeframe = entry_timeframe
            self._context_timeframe = context_timeframe

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._fetch_all_pairs()
            except Exception:
                LOGGER.exception("Необработанная ошибка в market data loop")
            self._stop_event.wait(self.interval_sec)

    def _fetch_all_pairs(self) -> None:
        with self._lock:
            pairs = list(self._active_pairs.items())

        for pair_id, (exchange, symbol) in pairs:
            ok = False
            delay = 0.4
            for _ in range(3):
                try:
                    snap = self._fetch_pair_snapshot(exchange, symbol)
                    if snap is None:
                        raise RuntimeError("Пустые свечи")
                    with self._lock:
                        self._snapshots[pair_id] = snap
                        self._exchange_health[exchange] = "OK"
                        self._last_update = datetime.utcnow()
                    ok = True
                    break
                except Exception as exc:
                    LOGGER.warning("Ошибка загрузки свечей %s %s: %s", exchange, symbol, exc)
                    time.sleep(delay)
                    delay *= 2
            if not ok:
                with self._lock:
                    self._failed_pairs.add(pair_id)
                    self._exchange_health[exchange] = "ERROR"
            time.sleep(0.1)

    def _client(self, exchange: str) -> ccxt.Exchange:
        ex = exchange.lower()
        if ex not in self._clients:
            exchange_class = getattr(ccxt, ex)
            self._clients[ex] = exchange_class({"enableRateLimit": True})
        return self._clients[ex]

    def _fetch_pair_snapshot(self, exchange: str, symbol: str) -> MarketSnapshot | None:
        client = self._client(exchange)
        with self._lock:
            entry_tf = self._entry_timeframe
            context_tf = self._context_timeframe

        entry = client.fetch_ohlcv(symbol, timeframe=entry_tf, limit=self.limit)
        context = client.fetch_ohlcv(symbol, timeframe=context_tf, limit=self.limit)
        if not entry or not context:
            return None
        return MarketSnapshot(entry_df=self._to_df(entry), context_df=self._to_df(context), updated_at=datetime.utcnow())

    @staticmethod
    def _to_df(ohlcv: list[list[float]]) -> pd.DataFrame:
        df = pd.DataFrame(ohlcv, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.dropna().tail(300).reset_index(drop=True)
