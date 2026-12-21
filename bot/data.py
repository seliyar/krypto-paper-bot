"""Kursdaten von Krakens öffentlicher Schnittstelle (kein Konto, kein Schlüssel nötig)."""
from __future__ import annotations

import time

import pandas as pd
import requests

BASE = "https://api.kraken.com/0/public"


def _get(path: str, params: dict) -> dict:
    last_err = None
    for attempt in range(3):
        try:
            r = requests.get(f"{BASE}/{path}", params=params, timeout=20)
            r.raise_for_status()
            data = r.json()
            if data.get("error"):
                raise RuntimeError(f"Kraken-Fehler: {data['error']}")
            return data["result"]
        except Exception as e:  # Netzwerk oder API
            last_err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Kraken nicht erreichbar: {last_err}")


def ohlc(pair: str, interval_min: int) -> pd.DataFrame:
    """Letzte bis zu 720 Kerzen. Die letzte Zeile ist die laufende, unfertige Kerze."""
    res = _get("OHLC", {"pair": pair, "interval": interval_min})
    key = next(k for k in res if k != "last")
    df = pd.DataFrame(
        res[key], columns=["time", "open", "high", "low", "close", "vwap", "volume", "count"]
    )
    for c in ["open", "high", "low", "close", "vwap", "volume"]:
        df[c] = df[c].astype(float)
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df.set_index("time")


def last_price(pair: str) -> float:
    res = _get("Ticker", {"pair": pair})
    key = next(iter(res))
    return float(res[key]["c"][0])
