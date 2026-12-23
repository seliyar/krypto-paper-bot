"""Trendfolge-Regel. Reine Funktionen, damit Bot und Backtest dieselbe Logik nutzen."""
from __future__ import annotations

import pandas as pd

from . import config as C


def indicators(df: pd.DataFrame) -> pd.DataFrame:
    """df braucht Spalten open, high, low, close (eine Zeile pro Kerze, aufsteigend)."""
    out = df.copy()
    out["sma_fast"] = out["close"].rolling(C.FAST_SMA).mean()
    out["sma_slow"] = out["close"].rolling(C.SLOW_SMA).mean()
    prev_close = out["close"].shift(1)
    tr = pd.concat(
        [out["high"] - out["low"], (out["high"] - prev_close).abs(), (out["low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    out["atr"] = tr.rolling(C.ATR_PERIOD).mean()
    return out


def wants_long(row: pd.Series) -> bool | None:
    """True = im Aufwärtstrend (halten/kaufen), False = raus, None = zu wenig Daten."""
    if pd.isna(row["sma_slow"]) or pd.isna(row["atr"]):
        return None
    return bool(row["close"] > row["sma_slow"] and row["sma_fast"] > row["sma_slow"])


def wants_short(row: pd.Series) -> bool | None:
    """Spiegelbild von wants_long: True = im Abwärtstrend (Short halten/eröffnen)."""
    if pd.isna(row["sma_slow"]) or pd.isna(row["atr"]):
        return None
    return bool(row["close"] < row["sma_slow"] and row["sma_fast"] < row["sma_slow"])


def position_size_eur(equity: float, price: float, atr: float, cash: float) -> float:
    """Wie viel EUR kaufen, damit ein Stop-Treffer höchstens RISK_PER_TRADE kostet."""
    stop_dist = C.STOP_ATR_MULT * atr
    if stop_dist <= 0:
        return 0.0
    units = (equity * C.RISK_PER_TRADE) / stop_dist
    eur = units * price
    eur = min(eur, equity * C.MAX_POSITION_SHARE, cash / (1 + C.FEE_RATE + C.SLIPPAGE))
    return eur if eur >= C.MIN_ORDER_EUR else 0.0
