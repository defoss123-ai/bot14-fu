from __future__ import annotations

from datetime import datetime, timedelta
import random


class SignalGenerator:
    def __init__(
        self,
        probability: float = 0.20,
        min_interval_sec: int = 8,
        max_interval_sec: int = 20,
    ) -> None:
        self._probability = probability
        self._min_interval_sec = min_interval_sec
        self._max_interval_sec = max_interval_sec
        self._next_signal_time: dict[int, datetime] = {}

    def _schedule_next(self, pair_id: int, now: datetime) -> None:
        sec = random.randint(self._min_interval_sec, self._max_interval_sec)
        self._next_signal_time[pair_id] = now + timedelta(seconds=sec)

    def generate_signal(self, pair_id: int) -> str | None:
        now = datetime.utcnow()
        due = self._next_signal_time.get(pair_id)
        if due is None:
            self._schedule_next(pair_id, now)
            return None

        if now < due:
            return None

        self._schedule_next(pair_id, now)
        if random.random() > self._probability:
            return None

        return random.choice(["ENTER_LONG", "ENTER_SHORT"])

    def forget_pair(self, pair_id: int) -> None:
        self._next_signal_time.pop(pair_id, None)
