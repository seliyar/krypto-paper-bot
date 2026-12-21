"""Backtest der Trendfolge-Regel auf Tageskerzen, mit Gebühren, Schlupf und denselben Risikogrenzen.

Aufruf: python backtest.py daten/BTC.csv daten/ETH.csv
CSV-Spalten: time,open,high,low,close  (time als Datum oder Unix-Sekunden)
Ohne Argumente lädt es die letzten 720 Tage direkt von Kraken.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from bot import config as C
from bot import strategy


def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    t = df["time"]
    df["time"] = pd.to_datetime(t, unit="s", utc=True) if pd.api.types.is_numeric_dtype(t) else pd.to_datetime(t, utc=True)
    return df.set_index("time")[["open", "high", "low", "close"]].astype(float).sort_index()


def run(frames: dict[str, pd.DataFrame]) -> tuple[pd.Series, list[dict]]:
    frames = {s: strategy.indicators(df) for s, df in frames.items()}
    idx = sorted(set.intersection(*(set(df.index) for df in frames.values())))
    cash, pos, trades, curve = C.START_CAPITAL_EUR, {}, [], []
    killed = False
    for i in range(1, len(idx)):
        t, prev = idx[i], idx[i - 1]
        bar = {s: df.loc[t] for s, df in frames.items()}
        sig_row = {s: df.loc[prev] for s, df in frames.items()}  # Entscheidung mit gestriger fertiger Kerze

        def eq(px):
            return cash + sum(p["units"] * px[s] for s, p in pos.items())

        opens = {s: b["open"] for s, b in bar.items()}

        def close_pos(s, price, reason):
            nonlocal cash
            p = pos.pop(s)
            fill = price * (1 - C.SLIPPAGE)
            proceeds = p["units"] * fill * (1 - C.FEE_RATE)
            cash += proceeds
            trades.append({"time": t, "sym": s, "pnl": proceeds - p["cost"], "reason": reason})

        # Ausstiege zur Eröffnung, wenn das Signal gestern weg war
        for s in list(pos):
            if strategy.wants_long(sig_row[s]) is False:
                close_pos(s, opens[s], "Trend vorbei")
        # Einstiege zur Eröffnung
        if not killed:
            for s in frames:
                if s in pos or strategy.wants_long(sig_row[s]) is not True:
                    continue
                eur = strategy.position_size_eur(eq(opens), opens[s], sig_row[s]["atr"], cash)
                if eur > 0:
                    fill = opens[s] * (1 + C.SLIPPAGE)
                    cash -= eur * (1 + C.FEE_RATE)
                    pos[s] = {"units": eur / fill, "cost": eur * (1 + C.FEE_RATE),
                              "stop": opens[s] - C.STOP_ATR_MULT * sig_row[s]["atr"]}
        # Stops im Tagesverlauf (Lücke unter den Stop: Ausführung zur Eröffnung)
        for s in list(pos):
            if bar[s]["low"] <= pos[s]["stop"]:
                close_pos(s, min(pos[s]["stop"], opens[s]), "Stop-Loss")
        closes = {s: b["close"] for s, b in bar.items()}
        # Not-Aus (im Backtest grob zum Tagesschluss geprüft)
        if eq(closes) <= C.START_CAPITAL_EUR * (1 - C.MAX_DRAWDOWN_KILL) and not killed:
            for s in list(pos):
                close_pos(s, closes[s], "NOT-AUS")
            killed = True
        # Stop nachziehen
        for s in pos:
            new_stop = closes[s] - C.STOP_ATR_MULT * frames[s].loc[t]["atr"]
            pos[s]["stop"] = max(pos[s]["stop"], new_stop)
        curve.append((t, eq(closes)))
    return pd.Series(dict(curve)), trades


def summary(name: str, curve: pd.Series) -> str:
    ret = curve.iloc[-1] / curve.iloc[0] - 1
    dd = (curve / curve.cummax() - 1).min()
    return f"{name:<28} Ende {curve.iloc[-1]:8.2f} €  Rendite {ret:+8.1%}  max. Rückgang {dd:7.1%}"


def main(argv: list[str]) -> None:
    if argv:
        frames = {Path(p).stem.upper(): load_csv(p) for p in argv}
    else:
        from bot import data
        frames = {sym: data.ohlc(pair, 1440).iloc[:-1][["open", "high", "low", "close"]] for pair, sym in C.PAIRS.items()}
    curve, trades = run(frames)
    print(f"Zeitraum: {curve.index[0].date()} bis {curve.index[-1].date()}  ({len(curve)} Tage)")
    print(summary("Bot-Strategie", curve))
    # Vergleich: am ersten Tag 50/50 kaufen und liegen lassen
    common = curve.index
    hold = sum((df.loc[common, "close"] / df.loc[common[0], "close"]) for df in frames.values()) / len(frames)
    print(summary("Kaufen und halten (50/50)", hold * C.START_CAPITAL_EUR * (1 - C.FEE_RATE)))
    wins = [t for t in trades if t["pnl"] > 0]
    print(f"Trades: {len(trades)}, Gewinner: {len(wins)} ({len(wins) / max(len(trades), 1):.0%}), "
          f"Summe Gewinn/Verlust: {sum(t['pnl'] for t in trades):+.2f} €")
    for r in sorted({t['reason'] for t in trades}):
        print(f"  Ausstieg '{r}': {sum(1 for t in trades if t['reason'] == r)}")


if __name__ == "__main__":
    main(sys.argv[1:])
