from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
import logging

from PySide6.QtCore import QObject, QTimer, Signal

from src.core.exchange_adapter import ExchangeAdapter
from src.core.indicators import atr_pct, range_bb_rsi_signal, trend_pullback_signal
from src.core.market_data import MarketDataService
from src.core.position_manager import PositionManager, VirtualPosition
from src.core.security import CredentialCipher, DecryptionError, SecretKeyError
from src.storage.repository import Repository, TradeCreate

LOGGER = logging.getLogger(__name__)


@dataclass
class LiveBracketInfo:
    entry_order_id: str | None
    tp_order_id: str | None
    sl_order_id: str | None


class TradingEngine(QObject):
    pairs_updated = Signal()
    stats_updated = Signal()
    mode_changed = Signal(str)

    def __init__(self, repository: Repository, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.repository = repository
        self.position_manager = PositionManager(self.repository.get_setting_int("max_concurrent_positions", 2))
        self.market_data = MarketDataService(interval_sec=45, limit=300)
        self.executor = ThreadPoolExecutor(max_workers=4)
        self._pending_entries: dict[int, Future] = {}
        self._pending_reconcile: dict[int, Future] = {}
        self._closing_pairs: set[int] = set()
        self._brackets: dict[int, LiveBracketInfo] = {}
        self._runtime_configs: dict[int, dict] = {}

        try:
            self.cipher = CredentialCipher()
        except (SecretKeyError, Exception):
            self.cipher = None

        self._loop_timer = QTimer(self)
        self._loop_timer.setInterval(1500)
        self._loop_timer.timeout.connect(self._on_loop_tick)
        self._cycle_timer = QTimer(self)
        self._cycle_timer.setInterval(5000)
        self._cycle_timer.timeout.connect(self._on_cycle_tick)

    def start(self) -> None:
        if getattr(self.executor, "_shutdown", False):
            self.executor = ThreadPoolExecutor(max_workers=4)
        self.market_data.start()
        self._loop_timer.start()
        self._cycle_timer.start()
        self.mode_changed.emit(self.current_mode())
        LOGGER.info("Движок запущен")

    def stop(self) -> None:
        self._loop_timer.stop()
        self._cycle_timer.stop()
        self.market_data.stop()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self._pending_entries.clear()
        self._pending_reconcile.clear()
        self._closing_pairs.clear()
        LOGGER.info("Движок остановлен")

    def restart(self) -> None:
        LOGGER.warning("Запрошен перезапуск движка")
        self.stop()
        self.start()

    def current_mode(self) -> str:
        return self.repository.get_setting("trading_mode") or "PAPER"

    def get_health_snapshot(self) -> dict:
        md = self.market_data.get_health_snapshot()
        active_pairs = len(self.repository.get_pairs_by_status(["RUNNING", "WAITING_SLOT", "IN_POSITION"]))
        in_position = len(self.repository.get_pairs_by_status(["IN_POSITION"]))
        return {
            "mode": self.current_mode(),
            "active_pairs": active_pairs,
            "in_position": in_position,
            "exchange_health": md["exchange_health"],
            "last_update": md["last_update"],
        }

    def _pair_mode(self, cfg: dict) -> str:
        pair_mode = str(cfg.get("paper_live_mode", "DEFAULT"))
        return self.current_mode() if pair_mode == "DEFAULT" else pair_mode

    def _runtime_config(self, pair_id: int) -> dict:
        if pair_id not in self._runtime_configs:
            cfg = self.repository.resolve_pair_config(pair_id)
            self._runtime_configs[pair_id] = cfg
            LOGGER.info("Resolved config pair_id=%s: %s", pair_id, cfg)
        return self._runtime_configs[pair_id]

    def close_position_manual(self, pair_id: int) -> tuple[bool, str]:
        pos = self.position_manager.get_position(pair_id)
        if not pos:
            return False, "По выбранной паре нет открытой позиции"
        cfg = self._runtime_config(pair_id)
        mode = self._pair_mode(cfg)
        if mode == "LIVE":
            self.executor.submit(self._manual_close_live, pair_id, pos)
            return True, "Запрошено закрытие позиции в LIVE"
        self._finalize_close(pos, pos.entry_price, "MANUAL", mode="PAPER")
        return True, "Позиция закрыта в PAPER"

    def _on_cycle_tick(self) -> None:
        try:
            if self.repository.increment_cycles_for_running() > 0:
                self.pairs_updated.emit()
        except Exception:
            LOGGER.exception("Ошибка в цикле инкремента")

    def _on_loop_tick(self) -> None:
        try:
            self.position_manager.set_max_positions(self.repository.get_setting_int("max_concurrent_positions", 2))
            if not self.repository.get_setting_bool("paper_trading_enabled", True):
                return

            active = self.repository.get_pairs_by_status(["RUNNING", "WAITING_SLOT", "IN_POSITION"])
            self.market_data.set_active_pairs([(p.id, p.exchange, p.symbol) for p in active])

            for pair_id in self.market_data.pop_failed_pairs():
                self.repository.mark_error(pair_id)
                LOGGER.error("Ошибка получения данных. Пара переведена в ERROR.")

            self._collect_async_results()
            self._process_open_positions()
            self._process_pair_signals()
        except Exception:
            LOGGER.exception("Критическая ошибка в loop движка")

    def _collect_async_results(self) -> None:
        touched = False
        for mapping in [self._pending_entries, self._pending_reconcile]:
            done = [pid for pid, future in mapping.items() if future.done()]
            for pid in done:
                fut = mapping.pop(pid)
                try:
                    fut.result()
                except Exception:
                    LOGGER.exception("Ошибка фоновой задачи pair_id=%s", pid)
                    self.repository.mark_error(pid)
                    touched = True
        if touched:
            self.pairs_updated.emit()
            self.stats_updated.emit()

    def _process_pair_signals(self) -> None:
        for pair in self.repository.get_pairs_by_status(["RUNNING", "WAITING_SLOT"]):
            if pair.id in self._pending_entries or self.position_manager.get_position(pair.id):
                continue
            cfg = self._runtime_config(pair.id)

            self.market_data.set_timeframes(cfg.get("timeframe_entry", "1m"), cfg.get("timeframe_context", "15m"))
            snap = self.market_data.get_snapshot(pair.id)
            if not snap or snap.entry_df.empty or snap.context_df.empty:
                continue

            strategy = cfg.get("strategy", "Trend Pullback")
            direction = cfg.get("direction", "BOTH")
            signal = range_bb_rsi_signal(snap.entry_df, direction) if strategy == "Range BB+RSI" else trend_pullback_signal(
                snap.entry_df, snap.context_df, direction
            )
            if signal is None:
                continue

            rejection = self._check_filters(snap.entry_df, cfg)
            if rejection:
                LOGGER.info("Сигнал отклонён: %s (%s %s)", rejection, pair.exchange, pair.symbol)
                continue

            if not self.position_manager.can_open_position():
                self.repository.set_waiting_slot(pair.id)
                LOGGER.info("Сигнал отклонен: нет свободного слота (%s %s)", pair.exchange, pair.symbol)
                self.pairs_updated.emit()
                continue

            mode = self._pair_mode(cfg)
            if mode == "LIVE":
                self._pending_entries[pair.id] = self.executor.submit(
                    self._open_live_position, pair.id, pair.exchange, pair.symbol, signal, snap.entry_df, cfg
                )
            else:
                self._open_paper_position(pair.id, pair.exchange, pair.symbol, signal, snap.entry_df, cfg)

    def _process_open_positions(self) -> None:
        for pos in self.position_manager.list_positions():
            if self.repository.get_pair_by_id(pos.pair_id) is None:
                self.position_manager.close_position(pos.pair_id)
                self._runtime_configs.pop(pos.pair_id, None)
                self._brackets.pop(pos.pair_id, None)
                continue
            cfg = self._runtime_config(pos.pair_id)
            mode = self._pair_mode(cfg)
            snap = self.market_data.get_snapshot(pos.pair_id)
            if not snap or snap.entry_df.empty:
                continue
            candle = snap.entry_df.iloc[-1]
            high, low, close = float(candle["high"]), float(candle["low"]), float(candle["close"])

            if pos.break_even_enabled and not pos.break_even_applied and self._should_apply_break_even(pos, close):
                pos.sl_price = pos.entry_price
                pos.break_even_applied = True
                self.position_manager.update_position(pos)
                LOGGER.info("Break-even активирован для %s %s", pos.exchange, pos.symbol)

            tp_hit = high >= pos.tp_price if pos.side == "LONG" else low <= pos.tp_price
            sl_hit = low <= pos.sl_price if pos.side == "LONG" else high >= pos.sl_price
            if mode == "LIVE":
                if pos.pair_id not in self._pending_reconcile:
                    self._pending_reconcile[pos.pair_id] = self.executor.submit(self._reconcile_live_position, pos.pair_id, pos.exchange, pos.symbol)
            else:
                if tp_hit:
                    self._finalize_close(pos, pos.tp_price, "TP", "PAPER")
                elif sl_hit:
                    self._finalize_close(pos, pos.sl_price, "SL", "PAPER")

    def _open_paper_position(self, pair_id: int, exchange: str, symbol: str, side: str, entry_df, cfg: dict) -> None:
        pos = self._build_position(pair_id, exchange, symbol, side, entry_df, cfg)
        if self.position_manager.register_position(pair_id, pos):
            self.repository.mark_in_position(pair_id)
            self.pairs_updated.emit()

    def _open_live_position(self, pair_id: int, exchange: str, symbol: str, side: str, entry_df, cfg: dict) -> None:
        creds = self._get_creds(exchange)
        if not creds:
            raise RuntimeError("API ключи не найдены")
        if not self.repository.api_test_recent_ok(exchange):
            raise RuntimeError("Нет свежего успешного теста API")

        adapter = ExchangeAdapter(exchange, creds)
        pos = self._build_position(pair_id, exchange, symbol, side, entry_df, cfg)
        info = adapter.get_market_info(symbol)
        qty_raw = pos.qty
        qty = ExchangeAdapter.round_down(qty_raw, info.step_size, info.qty_precision)
        if qty <= 0:
            raise RuntimeError("Некорректный размер позиции после округления")
        if info.min_qty > 0 and qty < info.min_qty:
            LOGGER.error("Отклонён ордер: qty_final меньше min_qty | qty_final=%.10f min_qty=%.10f", qty, info.min_qty)
            raise RuntimeError(f"Размер позиции меньше минимального лота биржи: {qty} < {info.min_qty}")
        notional = qty * pos.entry_price
        if info.min_notional > 0 and notional < info.min_notional:
            LOGGER.error(
                "Отклонён ордер: notional меньше min_notional | qty_final=%.10f entry_price=%.10f notional=%.10f min_notional=%.10f",
                qty,
                pos.entry_price,
                notional,
                info.min_notional,
            )
            raise RuntimeError(f"Номинал позиции меньше минимального для биржи: {notional:.6f} < {info.min_notional}")

        tp_raw = pos.tp_price
        sl_raw = pos.sl_price
        tp_direction = "down" if side == "LONG" else "up"
        sl_direction = "up" if side == "LONG" else "down"
        tp = ExchangeAdapter.round_price(tp_raw, info.tick_size, info.price_precision, direction=tp_direction)
        sl = ExchangeAdapter.round_price(sl_raw, info.tick_size, info.price_precision, direction=sl_direction)

        LOGGER.info(
            "LIVE rounding pair_id=%s %s %s | entry_price=%.10f qty_raw=%.10f qty_final=%.10f tp_raw=%.10f tp_final=%.10f sl_raw=%.10f sl_final=%.10f tick_size=%.10f step_size=%.10f",
            pair_id,
            exchange,
            symbol,
            pos.entry_price,
            qty_raw,
            qty,
            tp_raw,
            tp,
            sl_raw,
            sl,
            info.tick_size,
            info.step_size,
        )

        adapter.set_leverage(symbol, pos.leverage)
        entry_side = "buy" if side == "LONG" else "sell"
        exit_side = "sell" if side == "LONG" else "buy"
        entry_order = adapter.create_market_order(symbol, entry_side, qty, reduce_only=False)
        entry_id = entry_order.get("id") if isinstance(entry_order, dict) else None

        tp_order = sl_order = None
        try:
            tp_order = adapter.create_limit_order(symbol, exit_side, qty, tp, reduce_only=True)
            sl_order = adapter.create_stop_order(symbol, exit_side, qty, sl, reduce_only=True)
        except Exception as exc:
            if tp_order and tp_order.get("id"):
                adapter.cancel_order(tp_order["id"], symbol)
            if sl_order and sl_order.get("id"):
                adapter.cancel_order(sl_order["id"], symbol)
            adapter.close_position_market(symbol)
            self.repository.mark_error(pair_id)
            raise RuntimeError(f"Ошибка LIVE bracket: {exc}") from exc

        pos.qty = qty
        pos.tp_price = tp
        pos.sl_price = sl
        if self.position_manager.register_position(pair_id, pos):
            self._brackets[pair_id] = LiveBracketInfo(entry_id, (tp_order or {}).get("id"), (sl_order or {}).get("id"))
            self.repository.mark_in_position(pair_id)

    def _reconcile_live_position(self, pair_id: int, exchange: str, symbol: str) -> None:
        if pair_id in self._closing_pairs:
            return
        pos = self.position_manager.get_position(pair_id)
        if not pos:
            return
        creds = self._get_creds(exchange)
        if not creds:
            self.repository.mark_error(pair_id)
            self._closing_pairs.discard(pair_id)
            return
        adapter = ExchangeAdapter(exchange, creds)
        remote = adapter.fetch_open_position(symbol)
        if not remote.is_reliable:
            self.repository.mark_error(pair_id)
            raise RuntimeError("Невозможно надёжно определить состояние позиции на бирже")
        if remote.size > 0:
            return
        self._closing_pairs.add(pair_id)
        try:
            bracket = self._brackets.get(pair_id)
            if bracket:
                for oid in [bracket.tp_order_id, bracket.sl_order_id]:
                    if oid:
                        try:
                            adapter.cancel_order(oid, symbol)
                        except Exception:
                            pass
            ticker = adapter.fetch_ticker(symbol)
            self._finalize_close(pos, float(ticker.get("last") or pos.entry_price), "TP/SL", "LIVE")
        finally:
            self._closing_pairs.discard(pair_id)

    def _manual_close_live(self, pair_id: int, pos: VirtualPosition) -> None:
        if pair_id in self._closing_pairs:
            return
        self._closing_pairs.add(pair_id)
        creds = self._get_creds(pos.exchange)
        if not creds:
            self.repository.mark_error(pair_id)
            self._closing_pairs.discard(pair_id)
            return
        adapter = ExchangeAdapter(pos.exchange, creds)
        bracket = self._brackets.get(pair_id)
        if bracket:
            for oid in [bracket.tp_order_id, bracket.sl_order_id]:
                if oid:
                    try:
                        adapter.cancel_order(oid, pos.symbol)
                    except Exception:
                        pass
        try:
            adapter.close_position_market(pos.symbol)
            ticker = adapter.fetch_ticker(pos.symbol)
            self._finalize_close(pos, float(ticker.get("last") or pos.entry_price), "MANUAL", "LIVE")
        finally:
            self._closing_pairs.discard(pair_id)

    def _build_position(self, pair_id: int, exchange: str, symbol: str, side: str, entry_df, cfg: dict) -> VirtualPosition:
        entry = float(entry_df.iloc[-1]["close"])
        leverage = max(1, int(cfg.get("leverage", 10)))
        margin = float(cfg.get("margin_usdt", 10))
        tp_move = (float(cfg.get("tp_margin_pct", 5)) / leverage) / 100
        sl_move = (float(cfg.get("sl_margin_pct", 3)) / leverage) / 100
        qty = (margin * leverage) / entry if entry else 0.0
        tp = entry * (1 + tp_move) if side == "LONG" else entry * (1 - tp_move)
        sl = entry * (1 - sl_move) if side == "LONG" else entry * (1 + sl_move)
        return VirtualPosition(
            pair_id=pair_id,
            exchange=exchange,
            symbol=symbol,
            side=side,
            entry_price=entry,
            qty=qty,
            leverage=leverage,
            margin_usdt=margin,
            opened_at=datetime.utcnow(),
            tp_price=tp,
            sl_price=sl,
            break_even_enabled=bool(cfg.get("break_even_enabled", True)),
            break_even_trigger_pct=float(cfg.get("break_even_margin_pct", 2)),
        )

    def _check_filters(self, entry_df, cfg: dict) -> str | None:
        filters = cfg.get("filters", {})
        last = entry_df.iloc[-1]
        close = float(last["close"])
        spread_proxy = ((float(last["high"]) - float(last["low"])) / close) * 100 if close else 0.0
        max_spread = filters.get("max_spread_pct")
        if max_spread is not None and spread_proxy > float(max_spread):
            return "превышен спред"
        atr_value = atr_pct(entry_df, 14)
        min_atr = filters.get("min_atr_pct")
        max_atr = filters.get("max_atr_pct")
        if min_atr is not None and atr_value < float(min_atr):
            return "низкая волатильность"
        if max_atr is not None and atr_value > float(max_atr):
            return "высокая волатильность"
        min_vol = filters.get("min_candle_volume")
        if min_vol is not None and float(last["volume"]) < float(min_vol):
            return "недостаточный объём"
        return None

    def _should_apply_break_even(self, pos: VirtualPosition, close_price: float) -> bool:
        move_pct = ((close_price - pos.entry_price) / pos.entry_price) * 100 if pos.side == "LONG" else ((pos.entry_price - close_price) / pos.entry_price) * 100
        return move_pct * pos.leverage >= pos.break_even_trigger_pct

    def _finalize_close(self, pos: VirtualPosition, exit_price: float, reason: str, mode: str) -> None:
        closed = self.position_manager.close_position(pos.pair_id)
        if not closed:
            return
        pnl_usdt = (exit_price - pos.entry_price) * pos.qty if pos.side == "LONG" else (pos.entry_price - exit_price) * pos.qty
        pnl_pct = (pnl_usdt / pos.margin_usdt) * 100 if pos.margin_usdt else 0.0
        bracket = self._brackets.pop(pos.pair_id, None)
        self.repository.save_trade_and_update_pair(
            TradeCreate(
                pair_id=pos.pair_id,
                mode=mode,
                exchange=pos.exchange,
                symbol=pos.symbol,
                side=pos.side,
                entry_price=pos.entry_price,
                exit_price=exit_price,
                qty=pos.qty,
                pnl_usdt=pnl_usdt,
                pnl_pct=pnl_pct,
                exit_reason=reason,
                opened_at=pos.opened_at,
                closed_at=datetime.utcnow(),
                entry_order_id=bracket.entry_order_id if bracket else None,
                tp_order_id=bracket.tp_order_id if bracket else None,
                sl_order_id=bracket.sl_order_id if bracket else None,
            ),
            status_after_close="RUNNING",
        )
        self._runtime_configs.pop(pos.pair_id, None)
        self.pairs_updated.emit()
        self.stats_updated.emit()

    def _get_creds(self, exchange: str) -> dict[str, str] | None:
        if self.cipher is None:
            return None
        cred = self.repository.get_api_credentials(exchange)
        if cred is None:
            return None
        try:
            return {
                "api_key": self.cipher.decrypt(cred.api_key_enc),
                "api_secret": self.cipher.decrypt(cred.api_secret_enc),
                "password": self.cipher.decrypt(cred.password_enc) if cred.password_enc else "",
            }
        except DecryptionError:
            return None
