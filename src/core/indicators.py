from __future__ import annotations

import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    up = delta.clip(lower=0)
    down = -delta.clip(upper=0)
    avg_up = up.ewm(alpha=1 / period, adjust=False).mean()
    avg_down = down.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_up / avg_down.replace(0, 1e-9)
    return 100 - (100 / (1 + rs))


def bollinger_bands(series: pd.Series, period: int = 20, std_mult: float = 2.0) -> tuple[pd.Series, pd.Series, pd.Series]:
    mid = series.rolling(period).mean()
    std = series.rolling(period).std(ddof=0)
    upper = mid + std_mult * std
    lower = mid - std_mult * std
    return lower, mid, upper


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high = df["high"]
    low = df["low"]
    close = df["close"]

    plus_dm = (high.diff()).clip(lower=0)
    minus_dm = (-low.diff()).clip(lower=0)
    plus_dm = plus_dm.where(plus_dm > minus_dm, 0.0)
    minus_dm = minus_dm.where(minus_dm > plus_dm, 0.0)

    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    atr = tr.rolling(period).mean().replace(0, 1e-9)
    plus_di = 100 * (plus_dm.rolling(period).mean() / atr)
    minus_di = 100 * (minus_dm.rolling(period).mean() / atr)

    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, 1e-9)) * 100
    return dx.rolling(period).mean()


def atr_pct(df: pd.DataFrame, period: int = 14) -> float:
    high = df["high"]
    low = df["low"]
    close = df["close"]

    tr1 = high - low
    tr2 = (high - close.shift()).abs()
    tr3 = (low - close.shift()).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(period).mean().iloc[-1]
    last_close = close.iloc[-1]
    if pd.isna(atr) or last_close == 0:
        return 0.0
    return float((atr / last_close) * 100)


def trend_pullback_signal(entry_df: pd.DataFrame, context_df: pd.DataFrame, direction: str) -> str | None:
    if len(entry_df) < 30 or len(context_df) < 220:
        return None

    e = entry_df.copy()
    c = context_df.copy()
    e["ema9"] = ema(e["close"], 9)
    e["ema21"] = ema(e["close"], 21)
    c["ema200"] = ema(c["close"], 200)

    last = e.iloc[-1]
    prev = e.iloc[-2]
    ctx_last = c.iloc[-1]

    near_pullback = abs(last["close"] - last["ema9"]) / max(last["close"], 1e-9) < 0.003 or abs(
        last["close"] - last["ema21"]
    ) / max(last["close"], 1e-9) < 0.004

    if direction in {"BOTH", "LONG_ONLY"}:
        bullish = last["close"] > last["open"] and last["close"] > prev["close"]
        if ctx_last["close"] > ctx_last["ema200"] and near_pullback and bullish:
            return "LONG"

    if direction in {"BOTH", "SHORT_ONLY"}:
        bearish = last["close"] < last["open"] and last["close"] < prev["close"]
        if ctx_last["close"] < ctx_last["ema200"] and near_pullback and bearish:
            return "SHORT"

    return None


def range_bb_rsi_signal(entry_df: pd.DataFrame, direction: str) -> str | None:
    if len(entry_df) < 30:
        return None

    e = entry_df.copy()
    e["rsi"] = rsi(e["close"], 14)
    e["adx"] = adx(e, 14)
    e["bb_low"], _, e["bb_up"] = bollinger_bands(e["close"], 20, 2)
    last = e.iloc[-1]

    is_range = float(last["adx"]) < 18 if pd.notna(last["adx"]) else False

    if direction in {"BOTH", "LONG_ONLY"} and is_range:
        if last["low"] <= last["bb_low"] and float(last["rsi"]) < 35:
            return "LONG"

    if direction in {"BOTH", "SHORT_ONLY"} and is_range:
        if last["high"] >= last["bb_up"] and float(last["rsi"]) > 65:
            return "SHORT"

    return None
