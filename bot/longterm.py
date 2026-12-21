"""Langfrist-Depot (Spielgeld), geführt von Claude.

Claude trifft einmal pro Woche Entscheidungen und schreibt sie als Aufträge in
state/longterm_orders.json. Der Bot führt sie beim nächsten Lauf zum Live-Kurs aus
und überwacht danach Stop-Kurse und die Depot-Verlustgrenze rund um die Uhr.

Auftragsformat (Liste):
  {"action": "buy",  "pair": "SOLEUR", "symbol": "SOL", "eur": 30,
   "stop": 95.0, "thesis": "Kauf, weil ...", "exit_if": "Ausstieg, wenn ..."}
  {"action": "sell", "symbol": "SOL", "reason": "These erfüllt / widerlegt ..."}
  {"action": "set_stop", "symbol": "SOL", "stop": 110.0, "reason": "..."}
"""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

from . import config as C
from . import data

ROOT = Path(__file__).parent.parent
STATE = ROOT / "state" / "longterm.json"
ORDERS = ROOT / "state" / "longterm_orders.json"
TRADES = ROOT / "logs" / "longterm_trades.csv"

# ---- Harte Grenzen Langfrist-Depot ----
START_CAPITAL_EUR = 100.0
MAX_POSITION_SHARE = 0.40     # max. 40 % des Depots in einer Münze (beim Kauf)
MAX_STOP_DISTANCE = 0.25      # Stop muss gesetzt sein und höchstens 25 % unter dem Kaufkurs liegen
DEPOT_KILL = 0.20             # ab -20 % vom Startkapital: alles verkaufen, Depot gesperrt


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _save(path: Path, obj) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def _log(row: dict) -> None:
    new = not TRADES.exists()
    with TRADES.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "symbol", "side", "price", "units", "eur", "fee", "pnl_eur", "note"])
        if new:
            w.writeheader()
        w.writerow(row)


def default_state() -> dict:
    return {"cash": START_CAPITAL_EUR, "positions": {}, "killed": False, "created": _now(), "rejected": []}


def process(journal, alarm) -> dict:
    st = _load(STATE, default_state())
    orders = _load(ORDERS, [])
    prices: dict[str, float] = {}

    def price(sym: str, pair: str) -> float:
        if sym not in prices:
            prices[sym] = data.last_price(pair)
        return prices[sym]

    for sym, pos in st["positions"].items():
        price(sym, pos["pair"])

    def equity() -> float:
        return st["cash"] + sum(p["units"] * prices[s] for s, p in st["positions"].items())

    def sell(sym: str, note: str) -> None:
        pos = st["positions"].pop(sym)
        fill = prices[sym] * (1 - C.SLIPPAGE)
        gross = pos["units"] * fill
        fee = gross * C.FEE_RATE
        st["cash"] += gross - fee
        pnl = gross - fee - pos["cost_eur"]
        _log({"ts": _now(), "symbol": sym, "side": "SELL", "price": round(fill, 4), "units": pos["units"],
              "eur": round(gross, 2), "fee": round(fee, 4), "pnl_eur": round(pnl, 2), "note": note})
        journal("lt_sell", symbol=sym, price=fill, pnl_eur=round(pnl, 2), note=note)
        alarm(f"Langfrist-Depot: Verkauf {sym} zu {fill:,.4f} €, Ergebnis {pnl:+.2f} € ({note})")

    def reject(o: dict, why: str) -> None:
        st["rejected"] = (st.get("rejected", []) + [{"ts": _now(), "order": o, "why": why}])[-20:]
        journal("lt_rejected", order=o, why=why)
        alarm(f"Langfrist-Auftrag abgelehnt ({why}): {o}")

    # 1) Aufträge von Claude ausführen
    for o in orders:
        try:
            act, sym = o.get("action"), o.get("symbol")
            if act == "sell":
                if sym in st["positions"]:
                    sell(sym, o.get("reason", "Claude-Entscheidung"))
                else:
                    reject(o, "keine Position")
            elif act == "set_stop":
                pos = st["positions"].get(sym)
                if not pos:
                    reject(o, "keine Position")
                elif float(o["stop"]) >= prices[sym]:
                    reject(o, "Stop über aktuellem Kurs")
                else:
                    pos["stop"] = float(o["stop"])
                    journal("lt_set_stop", symbol=sym, stop=pos["stop"], reason=o.get("reason", ""))
            elif act == "buy":
                if st["killed"]:
                    reject(o, "Depot nach Verlustgrenze gesperrt")
                    continue
                if not o.get("thesis") or not o.get("exit_if"):
                    reject(o, "These oder Ausstiegsbedingung fehlt")
                    continue
                p = price(sym, o["pair"])
                stop = float(o.get("stop") or 0)
                if not (p * (1 - MAX_STOP_DISTANCE) <= stop < p):
                    reject(o, f"Stop fehlt oder mehr als {MAX_STOP_DISTANCE:.0%} unter Kurs {p:,.4f}")
                    continue
                held = st["positions"].get(sym, {}).get("units", 0) * p
                eur = min(float(o["eur"]), equity() * MAX_POSITION_SHARE - held,
                          st["cash"] / (1 + C.FEE_RATE + C.SLIPPAGE))
                if eur < C.MIN_ORDER_EUR:
                    reject(o, "Betrag zu klein, Positionsgrenze oder kein Bargeld")
                    continue
                fill = p * (1 + C.SLIPPAGE)
                fee = eur * C.FEE_RATE
                units = eur / fill
                st["cash"] -= eur + fee
                pos = st["positions"].get(sym)
                if pos:  # Nachkauf
                    pos["units"] += units
                    pos["cost_eur"] += eur + fee
                    pos["entry"] = pos["cost_eur"] / pos["units"]
                    pos["stop"] = max(pos["stop"], stop)
                else:
                    st["positions"][sym] = {"pair": o["pair"], "units": units, "entry": fill, "stop": stop,
                                            "cost_eur": eur + fee, "opened": _now(),
                                            "thesis": o["thesis"], "exit_if": o["exit_if"]}
                _log({"ts": _now(), "symbol": sym, "side": "BUY", "price": round(fill, 4), "units": units,
                      "eur": round(eur, 2), "fee": round(fee, 4), "pnl_eur": "", "note": o["thesis"][:200]})
                journal("lt_buy", symbol=sym, price=fill, eur=round(eur, 2), stop=stop)
                alarm(f"Langfrist-Depot: Kauf {sym} für {eur:.2f} € zu {fill:,.4f} €, Stop {stop:,.4f} €")
            else:
                reject(o, "unbekannte Aktion")
        except Exception as e:  # ein kaputter Auftrag darf den Rest nicht aufhalten
            reject(o, f"Fehler: {e}")
    if orders:
        _save(ORDERS, [])

    # 2) Stops und Depot-Verlustgrenze, rund um die Uhr
    for sym in list(st["positions"]):
        if prices[sym] <= st["positions"][sym]["stop"]:
            sell(sym, "Stop-Kurs erreicht")
    if not st["killed"] and equity() <= START_CAPITAL_EUR * (1 - DEPOT_KILL):
        for sym in list(st["positions"]):
            sell(sym, "DEPOT-VERLUSTGRENZE -20 %")
        st["killed"] = True
        alarm("Langfrist-Depot: Verlustgrenze -20 % erreicht, alles verkauft, Depot gesperrt bis Seli freigibt")

    st["equity"] = round(equity(), 2)
    st["last_run"] = _now()
    _save(STATE, st)
    return {"state": st, "prices": prices}


def report_lines(lt: dict) -> list[str]:
    st, prices = lt["state"], lt["prices"]
    eq = st["equity"]
    lines = [
        "",
        "## Langfrist-Depot (von Claude geführt, Spielgeld)",
        "",
        f"Depotwert: **{eq:.2f} €** (Start {START_CAPITAL_EUR:.0f} €, {eq / START_CAPITAL_EUR - 1:+.2%}), "
        f"Bargeld {st['cash']:.2f} €" + (" — **GESPERRT (Verlustgrenze)**" if st["killed"] else ""),
        "",
    ]
    if st["positions"]:
        lines += ["| Münze | Kurs € | Einstieg € | Ergebnis | Stop € | These | Ausstieg, wenn |", "|---|---|---|---|---|---|---|"]
        for s, p in st["positions"].items():
            pnl = p["units"] * prices[s] / p["cost_eur"] - 1
            lines.append(f"| {s} | {prices[s]:,.4f} | {p['entry']:,.4f} | {pnl:+.1%} | {p['stop']:,.4f} | "
                         f"{p['thesis']} | {p['exit_if']} |")
    else:
        lines.append("Keine Positionen. Begründungen der Entscheidungen: [`THESEN.md`](THESEN.md)")
    return lines
