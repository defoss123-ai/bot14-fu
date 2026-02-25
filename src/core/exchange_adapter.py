from __future__ import annotations

from dataclasses import dataclass
import logging
import math
import time

import ccxt

LOGGER = logging.getLogger(__name__)


class NotSupportedError(Exception):
    pass


@dataclass
class MarketInfo:
    tick_size: float
    step_size: float
    min_qty: float
    min_notional: float
    price_precision: int
    qty_precision: int


@dataclass
class PositionInfo:
    size: float
    side: str
    entry_price: float
    unrealized_pnl: float
    is_reliable: bool = True


class ExchangeAdapter:
    def __init__(self, exchange_name: str, creds: dict[str, str]) -> None:
        self.exchange_name = exchange_name.upper()
        exchange_class = getattr(ccxt, self.exchange_name.lower())
        cfg: dict[str, object] = {
            "apiKey": creds.get("api_key", ""),
            "secret": creds.get("api_secret", ""),
            "enableRateLimit": True,
        }
        if creds.get("password"):
            cfg["password"] = creds["password"]

        if self.exchange_name == "BINANCE":
            cfg["options"] = {"defaultType": "future"}
        elif self.exchange_name == "BYBIT":
            cfg["options"] = {"defaultType": "swap"}
        elif self.exchange_name in {"MEXC", "HTX"}:
            cfg["options"] = {"defaultType": "swap"}

        self.client = exchange_class(cfg)
        self.client.load_markets()

    def _retry(self, func, *args, **kwargs):
        for i in range(3):
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                text = str(exc).lower()
                if any(k in text for k in ["insufficient", "invalid", "not support", "unsupported", "symbol"]):
                    raise
                if i >= 2:
                    raise
                time.sleep(0.6)

    def test_connection(self) -> tuple[bool, str]:
        try:
            bal = self._retry(self.client.fetch_balance)
            return True, f"OK, баланс получен ({'USDT' if isinstance(bal, dict) else 'n/a'})"
        except Exception as exc:
            return False, f"Ошибка: {exc}"

    def set_leverage(self, symbol: str, leverage: int) -> None:
        if hasattr(self.client, "set_leverage"):
            self._retry(self.client.set_leverage, leverage, symbol)

    def get_market_info(self, symbol: str) -> MarketInfo:
        market = self.client.market(symbol)
        limits = market.get("limits", {})
        precision = market.get("precision", {})
        price_precision = int(precision.get("price", 8) or 8)
        qty_precision = int(precision.get("amount", 8) or 8)

        step = float((market.get("info", {}) or {}).get("stepSize") or (limits.get("amount", {}) or {}).get("min") or 0)
        tick = float((market.get("info", {}) or {}).get("tickSize") or (limits.get("price", {}) or {}).get("min") or 0)
        min_qty = float((limits.get("amount", {}) or {}).get("min") or 0)
        min_notional = float((limits.get("cost", {}) or {}).get("min") or 0)
        if step == 0:
            step = 10 ** (-qty_precision)
        if tick == 0:
            tick = 10 ** (-price_precision)

        return MarketInfo(
            tick_size=tick,
            step_size=step,
            min_qty=min_qty,
            min_notional=min_notional,
            price_precision=price_precision,
            qty_precision=qty_precision,
        )

    def fetch_ticker(self, symbol: str) -> dict:
        return self._retry(self.client.fetch_ticker, symbol)

    def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
        return self._retry(self.client.fetch_ohlcv, symbol, timeframe=timeframe, limit=limit)

    def create_market_order(self, symbol: str, side: str, qty: float, reduce_only: bool = False):
        params = {"reduceOnly": reduce_only}
        return self._retry(self.client.create_order, symbol, "market", side.lower(), qty, None, params)

    def create_limit_order(self, symbol: str, side: str, qty: float, price: float, reduce_only: bool = False, post_only: bool = False):
        params = {"reduceOnly": reduce_only, "postOnly": post_only}
        return self._retry(self.client.create_order, symbol, "limit", side.lower(), qty, price, params)

    def create_stop_order(self, symbol: str, side: str, qty: float, stop_price: float, reduce_only: bool = True):
        params = {"reduceOnly": reduce_only, "stopPrice": stop_price}
        try:
            return self._retry(self.client.create_order, symbol, "stop_market", side.lower(), qty, None, params)
        except Exception:
            LOGGER.warning("stop_market недоступен, fallback на stop_limit")
            return self._retry(self.client.create_order, symbol, "stop", side.lower(), qty, stop_price, params)

    def cancel_order(self, order_id: str, symbol: str):
        return self._retry(self.client.cancel_order, order_id, symbol)

    def fetch_open_position(self, symbol: str) -> PositionInfo:
        if not hasattr(self.client, "fetch_positions"):
            raise NotSupportedError("Биржа не поддерживает fetch_positions для LIVE reconcile")

        positions = self._retry(self.client.fetch_positions, [symbol])
        saw_symbol_data = False
        for pos in positions:
            if not isinstance(pos, dict):
                continue
            info_symbol = str(pos.get("symbol") or pos.get("future") or "")
            if info_symbol and info_symbol != symbol:
                continue
            saw_symbol_data = True
            contracts = float(pos.get("contracts") or pos.get("positionAmt") or 0)
            if contracts != 0:
                side = (pos.get("side") or ("long" if contracts > 0 else "short")).upper()
                return PositionInfo(
                    size=abs(contracts),
                    side="LONG" if "LONG" in side else "SHORT",
                    entry_price=float(pos.get("entryPrice") or pos.get("entry_price") or 0),
                    unrealized_pnl=float(pos.get("unrealizedPnl") or pos.get("unrealizedPnl") or 0),
                    is_reliable=True,
                )

        if positions and not saw_symbol_data:
            return PositionInfo(size=0.0, side="", entry_price=0.0, unrealized_pnl=0.0, is_reliable=False)
        return PositionInfo(size=0.0, side="", entry_price=0.0, unrealized_pnl=0.0, is_reliable=True)

    def close_position_market(self, symbol: str):
        pos = self.fetch_open_position(symbol)
        if pos.size <= 0:
            return None
        side = "sell" if pos.side == "LONG" else "buy"
        return self._retry(self.client.create_order, symbol, "market", side, pos.size, None, {"reduceOnly": True})

    @staticmethod
    def round_down(value: float, step: float, precision: int) -> float:
        if step <= 0:
            return float(f"{value:.{precision}f}")
        return float(f"{math.floor(value / step) * step:.{precision}f}")

    @staticmethod
    def round_price(value: float, tick: float, precision: int) -> float:
        if tick <= 0:
            return float(f"{value:.{precision}f}")
        return float(f"{round(value / tick) * tick:.{precision}f}")
