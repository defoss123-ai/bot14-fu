from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import threading


@dataclass
class VirtualPosition:
    pair_id: int
    exchange: str
    symbol: str
    side: str
    entry_price: float
    qty: float
    leverage: int
    margin_usdt: float
    opened_at: datetime
    tp_price: float
    sl_price: float
    break_even_enabled: bool
    break_even_trigger_pct: float
    break_even_applied: bool = False


class PositionManager:
    def __init__(self, max_positions: int) -> None:
        self._max_positions = max(1, max_positions)
        self._positions: dict[int, VirtualPosition] = {}
        self._lock = threading.Lock()

    def set_max_positions(self, value: int) -> None:
        with self._lock:
            self._max_positions = max(1, value)

    def can_open_position(self) -> bool:
        with self._lock:
            return len(self._positions) < self._max_positions

    def register_position(self, pair_id: int, position_obj: VirtualPosition) -> bool:
        with self._lock:
            if pair_id in self._positions:
                return False
            if len(self._positions) >= self._max_positions:
                return False
            self._positions[pair_id] = position_obj
            return True

    def close_position(self, pair_id: int) -> VirtualPosition | None:
        with self._lock:
            return self._positions.pop(pair_id, None)

    def get_position(self, pair_id: int) -> VirtualPosition | None:
        with self._lock:
            return self._positions.get(pair_id)

    def list_positions(self) -> list[VirtualPosition]:
        with self._lock:
            return list(self._positions.values())

    def update_position(self, position: VirtualPosition) -> None:
        with self._lock:
            if position.pair_id in self._positions:
                self._positions[position.pair_id] = position
