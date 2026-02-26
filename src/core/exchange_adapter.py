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
        self.client = self.create_futures_client(self.exchange_name, creds)

    @staticmethod
    def _build_ccxt_config(creds: dict[str, str]) -> dict[str, object]:
        exchange_class = getattr(ccxt, self.exchange_name.lower())
        cfg: dict[str, object] = {
            "apiKey": creds.get("api_key", ""),
            "secret": creds.get("api_secret", ""),
            "enableRateLimit": True,
        }
        if creds.get("password"):
            cfg["password"] = creds["password"]
        return cfg

    @classmethod
    def create_spot_client(cls, exchange_name: str, creds: dict[str, str]) -> ccxt.Exchange:
        name = exchange_name.upper()
        cfg = cls._build_ccxt_config(creds)
        if name == "BINANCE":
            client = ccxt.binance(cfg)
        elif name == "BYBIT":
            cfg["options"] = {"defaultType": "spot"}
            client = ccxt.bybit(cfg)
        else:
            exchange_class = getattr(ccxt, name.lower())
            client = exchange_class(cfg)
        client.load_markets()
        return client

    @classmethod
    def create_futures_client(cls, exchange_name: str, creds: dict[str, str]) -> ccxt.Exchange:
        name = exchange_name.upper()
        cfg = cls._build_ccxt_config(creds)
        if name == "BINANCE":
            client = ccxt.binanceusdm(cfg)
        elif name == "BYBIT":
            cfg["options"] = {"defaultType": "swap"}
            client = ccxt.bybit(cfg)
        elif name in {"MEXC", "HTX"}:
            cfg["options"] = {"defaultType": "swap"}
            exchange_class = getattr(ccxt, name.lower())
            client = exchange_class(cfg)
        else:
            exchange_class = getattr(ccxt, name.lower())
            client = exchange_class(cfg)
        client.load_markets()
        return client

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

    def resolve_futures_symbol(self, user_symbol: str) -> str:
        symbol = user_symbol.strip().upper()
        if symbol in self.client.markets:
            return symbol

        if ":" not in symbol and "/" in symbol:
            base, quote = symbol.split("/", 1)
            candidate = f"{base}/{quote}:{quote}"
            if candidate in self.client.markets:
                return candidate

        for market_symbol, market in self.client.markets.items():
            if not isinstance(market, dict):
                continue
            if market.get("spot"):
                continue
            base = str(market.get("base") or "").upper()
            quote = str(market.get("quote") or "").upper()
            settle = str(market.get("settle") or quote).upper()
            if "/" in symbol:
                u_base, u_quote = symbol.split("/", 1)
                if base == u_base and quote == u_quote:
                    return market_symbol
                if base == u_base and settle == u_quote:
                    return market_symbol
        raise RuntimeError(f"Фьючерсный символ не найден для {user_symbol}")

    @staticmethod
    def extract_usdt_balance(balance: dict) -> tuple[float | None, float | None]:
        free = total = None
        if not isinstance(balance, dict):
            return free, total

        free_map = balance.get("free") if isinstance(balance.get("free"), dict) else {}
        total_map = balance.get("total") if isinstance(balance.get("total"), dict) else {}
        usdt_obj = balance.get("USDT") if isinstance(balance.get("USDT"), dict) else {}
        info = balance.get("info") if isinstance(balance.get("info"), dict) else {}

        if "USDT" in free_map:
            free = float(free_map.get("USDT") or 0)
        elif "free" in usdt_obj:
            free = float(usdt_obj.get("free") or 0)

        if "USDT" in total_map:
            total = float(total_map.get("USDT") or 0)
        elif "total" in usdt_obj:
            total = float(usdt_obj.get("total") or 0)

        if free is None and isinstance(info.get("availableBalance"), (int, float, str)):
            free = float(info.get("availableBalance") or 0)
        if total is None and isinstance(info.get("totalWalletBalance"), (int, float, str)):
            total = float(info.get("totalWalletBalance") or 0)

        return free, total

    @classmethod
    def test_connection(cls, exchange_name: str, creds: dict[str, str]) -> tuple[bool, str]:
        name = exchange_name.upper()
        lines: list[str] = []
        spot_ok = False
        futures_ok = False

        try:
            spot = cls.create_spot_client(name, creds)
            spot_bal = spot.fetch_balance()
            s_free, s_total = cls.extract_usdt_balance(spot_bal)
            lines.append(f"SPOT USDT: free={s_free if s_free is not None else 'n/a'} total={s_total if s_total is not None else 'n/a'}")
            spot_ok = True
        except Exception as exc:
            lines.append(f"SPOT: ошибка ({exc})")

        try:
            fut = cls.create_futures_client(name, creds)
            fut_bal = fut.fetch_balance()
            f_free, f_total = cls.extract_usdt_balance(fut_bal)
            lines.append(f"FUTURES USDT: free={f_free if f_free is not None else 'n/a'} total={f_total if f_total is not None else 'n/a'}")
            futures_ok = True
        except Exception:
            lines.append("Фьючерсы: не поддерживается")

        if not spot_ok and not futures_ok:
            return False, "\n".join(lines)
        return True, "Подключение успешно.\n" + "\n".join(lines)

    def set_leverage(self, symbol: str, leverage: int) -> None:
        symbol = self.resolve_futures_symbol(symbol)
        if hasattr(self.client, "set_leverage"):
            self._retry(self.client.set_leverage, leverage, symbol)

    def get_market_info(self, symbol: str) -> MarketInfo:
        symbol = self.resolve_futures_symbol(symbol)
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
        symbol = self.resolve_futures_symbol(symbol)
        return self._retry(self.client.fetch_ticker, symbol)

    def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
        symbol = self.resolve_futures_symbol(symbol)
        return self._retry(self.client.fetch_ohlcv, symbol, timeframe=timeframe, limit=limit)

    def create_market_order(self, symbol: str, side: str, qty: float, reduce_only: bool = False):
        symbol = self.resolve_futures_symbol(symbol)
        return self._retry(self.client.fetch_ticker, symbol)

    def fetch_ohlcv(self, symbol: str, timeframe: str, limit: int):
        return self._retry(self.client.fetch_ohlcv, symbol, timeframe=timeframe, limit=limit)

    def create_market_order(self, symbol: str, side: str, qty: float, reduce_only: bool = False):
        params = {"reduceOnly": reduce_only}
        return self._retry(self.client.create_order, symbol, "market", side.lower(), qty, None, params)

    def create_limit_order(self, symbol: str, side: str, qty: float, price: float, reduce_only: bool = False, post_only: bool = False):
        symbol = self.resolve_futures_symbol(symbol)
        params = {"reduceOnly": reduce_only, "postOnly": post_only}
        return self._retry(self.client.create_order, symbol, "limit", side.lower(), qty, price, params)

    def create_stop_order(self, symbol: str, side: str, qty: float, stop_price: float, reduce_only: bool = True):
        symbol = self.resolve_futures_symbol(symbol)
        params = {"reduceOnly": reduce_only, "stopPrice": stop_price}
        try:
            return self._retry(self.client.create_order, symbol, "stop_market", side.lower(), qty, None, params)
        except Exception:
            LOGGER.warning("stop_market недоступен, fallback на stop_limit")
            return self._retry(self.client.create_order, symbol, "stop", side.lower(), qty, stop_price, params)

    def cancel_order(self, order_id: str, symbol: str):
        symbol = self.resolve_futures_symbol(symbol)
        return self._retry(self.client.cancel_order, order_id, symbol)

    def fetch_open_position(self, symbol: str) -> PositionInfo:
        symbol = self.resolve_futures_symbol(symbol)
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
        symbol = self.resolve_futures_symbol(symbol)
        pos = self.fetch_open_position(symbol)
        if pos.size <= 0:
            return None
        side = "sell" if pos.side == "LONG" else "buy"
        return self._retry(self.client.create_order, symbol, "market", side, pos.size, None, {"reduceOnly": True})

    @staticmethod
    def floor_to_step(value: float, step: float) -> float:
        if step <= 0:
            return value
        return math.floor(value / step) * step

    @staticmethod
    def ceil_to_step(value: float, step: float) -> float:
        if step <= 0:
            return value
        return math.ceil(value / step) * step

    @staticmethod
    def round_down(value: float, step: float, precision: int) -> float:
        rounded = ExchangeAdapter.floor_to_step(value, step)
        return float(f"{rounded:.{precision}f}")

    @staticmethod
    def round_price(value: float, tick: float, precision: int, direction: str = "nearest") -> float:
        if direction == "down":
            rounded = ExchangeAdapter.floor_to_step(value, tick)
        elif direction == "up":
            rounded = ExchangeAdapter.ceil_to_step(value, tick)
        else:
            rounded = round(value / tick) * tick if tick > 0 else value
        return float(f"{rounded:.{precision}f}")
    def round_down(value: float, step: float, precision: int) -> float:
        if step <= 0:
            return float(f"{value:.{precision}f}")
        return float(f"{math.floor(value / step) * step:.{precision}f}")

    @staticmethod
    def round_price(value: float, tick: float, precision: int) -> float:
        if tick <= 0:
            return float(f"{value:.{precision}f}")
        return float(f"{round(value / tick) * tick:.{precision}f}")
