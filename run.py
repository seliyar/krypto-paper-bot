"""Ein Durchlauf des Paper-Trading-Bots. Wird alle 15 Minuten von GitHub Actions gestartet.

Handelt nur mit Spielgeld. Es gibt hier keinen Code, der echte Orders sendet.
"""
from __future__ import annotations

import csv
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

from bot import config as C
from bot import data, longterm, strategy

ROOT = Path(__file__).parent
STATE = ROOT / "state" / "state.json"
CONTROL = ROOT / "state" / "control.json"
NEWS = ROOT / "state" / "news.json"        # Nachrichten-Ampel, gesetzt von Claude bei jeder Kontrolle
NEWS_MAX_AGE_H = 3                         # ältere Ampel gilt als Gelb (Vorsicht, wenn Kontrollen ausfallen)
TRADES = ROOT / "logs" / "trades.csv"
EQUITY = ROOT / "logs" / "equity.csv"
JOURNAL = ROOT / "logs" / "journal.jsonl"
ALARM = ROOT / "ALARM.md"   # existiert nur, wenn dieser Lauf etwas Ungewöhnliches gesehen hat

PRICE_JUMP_ALARM = 0.05     # Alarm bei mehr als 5 % Kursbewegung innerhalb ca. 1 Stunde
ALARMS: list[str] = []
PREFIX = ""

# Zwei Kurzfrist-Bots mit eigenem Spielgeld, gleicher Logik und gleichen harten Grenzen.
PROFILES = {
    "tages": {"label": "Tages-Bot", "candle": 1440, "fast": 20, "slow": 50, "stop": 2.5,
              "state": "state/state.json", "trades": "logs/trades.csv", "equity": "logs/equity.csv"},
    # Experiment (Seli, 21.12.2026): 4-Stunden-Kerzen. Backtest Aug–Dez 2026 negativ (-8 %), läuft trotzdem zum Vergleich.
    "schnell": {"label": "Schneller Bot (4h, Experiment)", "candle": 240, "fast": 20, "slow": 100, "stop": 3.0,
                "state": "state/state_fast.json", "trades": "logs/trades_fast.csv", "equity": "logs/equity_fast.csv"},
    # Experiment (Seli, 23.12.2026): Tages-Regeln, zusätzlich Shorts im Abwärtstrend. Kein Hebel,
    # Short voll mit Bargeld gedeckt, Leihgebühren eingerechnet. Backtest 2025–2026: +10 % (max. -21 %).
    "short": {"label": "Short-Bot (Tages, Experiment)", "candle": 1440, "fast": 20, "slow": 50, "stop": 2.5,
              "shorts": True,
              "state": "state/state_short.json", "trades": "logs/trades_short.csv", "equity": "logs/equity_short.csv"},
}


def use_profile(name: str) -> dict:
    global STATE, TRADES, EQUITY, PREFIX
    pr = PROFILES[name]
    STATE, TRADES, EQUITY = ROOT / pr["state"], ROOT / pr["trades"], ROOT / pr["equity"]
    PREFIX = "" if name == "tages" else f"[{pr['label']}] "
    C.CANDLE_MINUTES, C.FAST_SMA, C.SLOW_SMA, C.STOP_ATR_MULT = pr["candle"], pr["fast"], pr["slow"], pr["stop"]
    return pr


def alarm(text: str) -> None:
    ALARMS.append(PREFIX + text)
REPORT = ROOT / "REPORT.md"


def now() -> datetime:
    return datetime.now(timezone.utc)


def load_json(path: Path, default: dict) -> dict:
    return json.loads(path.read_text()) if path.exists() else default


def save_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def journal(event: str, **kw) -> None:
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    with JOURNAL.open("a") as f:
        f.write(json.dumps({"ts": now().isoformat(timespec="seconds"), "event": event, **kw}, ensure_ascii=False) + "\n")


def log_trade(row: dict) -> None:
    new = not TRADES.exists()
    with TRADES.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["ts", "symbol", "side", "price", "units", "eur", "fee", "reason", "pnl_eur"])
        if new:
            w.writeheader()
        w.writerow(row)


def default_state() -> dict:
    return {
        "cash": C.START_CAPITAL_EUR,
        "positions": {},
        "day": None,
        "day_start_equity": C.START_CAPITAL_EUR,
        "killed": False,
        "last_exit_candle": {},
        "created": now().isoformat(timespec="seconds"),
    }


def pos_value(pos: dict, price: float) -> float:
    """Wert einer Position: Long = Stückzahl x Kurs, Short = hinterlegtes Geld + Gewinn/Verlust."""
    if pos.get("side") == "short":
        return pos["collateral"] + pos["units"] * (pos["entry"] - price)
    return pos["units"] * price


def open_short(state: dict, sym: str, price: float, eur: float, stop: float) -> None:
    fill = price * (1 - C.SLIPPAGE)
    fee = eur * (C.FEE_RATE + C.MARGIN_OPEN_FEE)
    units = eur / fill
    state["cash"] -= eur + fee
    state["positions"][sym] = {"side": "short", "units": units, "entry": fill, "stop": stop, "collateral": eur,
                               "costs_eur": fee, "opened": now().isoformat(timespec="seconds"),
                               "fees_until": now().isoformat(timespec="seconds")}
    log_trade({"ts": now().isoformat(timespec="seconds"), "symbol": sym, "side": "SHORT", "price": round(fill, 2),
               "units": units, "eur": round(eur, 2), "fee": round(fee, 4), "reason": "Abwärtstrend", "pnl_eur": ""})
    journal("short", symbol=sym, price=fill, eur=round(eur, 2), stop=round(stop, 2))
    alarm(f"Short {sym} für {eur:.2f} € zu {fill:,.2f} €, Stop {stop:,.2f} €")


def charge_rollover(state: dict) -> None:
    """Leihgebühr für offene Shorts seit der letzten Abrechnung (anteilig je 4 Stunden)."""
    for sym, pos in state["positions"].items():
        if pos.get("side") != "short":
            continue
        hours = (now() - datetime.fromisoformat(pos["fees_until"])).total_seconds() / 3600
        fee = pos["units"] * pos["entry"] * C.MARGIN_ROLLOVER_4H * hours / 4
        state["cash"] -= fee
        pos["costs_eur"] += fee
        pos["fees_until"] = now().isoformat(timespec="seconds")


def cover(state: dict, sym: str, price: float, reason: str) -> None:
    pos = state["positions"].pop(sym)
    fill = price * (1 + C.SLIPPAGE)
    fee = pos["units"] * fill * C.FEE_RATE
    gain = pos["units"] * (pos["entry"] - fill) - fee
    state["cash"] += pos["collateral"] + gain
    pnl = gain - pos["costs_eur"]
    log_trade({"ts": now().isoformat(timespec="seconds"), "symbol": sym, "side": "COVER", "price": round(fill, 2),
               "units": pos["units"], "eur": round(pos["units"] * fill, 2), "fee": round(fee, 4), "reason": reason,
               "pnl_eur": round(pnl, 2)})
    journal("cover", symbol=sym, price=fill, reason=reason, pnl_eur=round(pnl, 2))
    alarm(f"Short {sym} geschlossen ({reason}) zu {fill:,.2f} €, Ergebnis {pnl:+.2f} €")


def sell(state: dict, sym: str, price: float, reason: str) -> None:
    if state["positions"][sym].get("side") == "short":
        return cover(state, sym, price, reason)
    pos = state["positions"].pop(sym)
    fill = price * (1 - C.SLIPPAGE)
    gross = pos["units"] * fill
    fee = gross * C.FEE_RATE
    state["cash"] += gross - fee
    pnl = gross - fee - pos["cost_eur"]
    log_trade({"ts": now().isoformat(timespec="seconds"), "symbol": sym, "side": "SELL", "price": round(fill, 2),
               "units": pos["units"], "eur": round(gross, 2), "fee": round(fee, 4), "reason": reason,
               "pnl_eur": round(pnl, 2)})
    journal("sell", symbol=sym, price=fill, reason=reason, pnl_eur=round(pnl, 2))
    alarm(f"Verkauf {sym} ({reason}) zu {fill:,.2f} €, Ergebnis {pnl:+.2f} €")


def buy(state: dict, sym: str, price: float, eur: float, stop: float) -> None:
    fill = price * (1 + C.SLIPPAGE)
    fee = eur * C.FEE_RATE
    units = eur / fill
    state["cash"] -= eur + fee
    state["positions"][sym] = {"units": units, "entry": fill, "stop": stop, "cost_eur": eur + fee,
                               "opened": now().isoformat(timespec="seconds")}
    log_trade({"ts": now().isoformat(timespec="seconds"), "symbol": sym, "side": "BUY", "price": round(fill, 2),
               "units": units, "eur": round(eur, 2), "fee": round(fee, 4), "reason": "Trend-Signal", "pnl_eur": ""})
    journal("buy", symbol=sym, price=fill, eur=round(eur, 2), stop=round(stop, 2))
    alarm(f"Kauf {sym} für {eur:.2f} € zu {fill:,.2f} €, Stop {stop:,.2f} €")


def run_profile(name: str) -> dict:
    pr = use_profile(name)
    for d in (STATE.parent, TRADES.parent):
        d.mkdir(parents=True, exist_ok=True)
    state = load_json(STATE, default_state())
    control = load_json(CONTROL, {"trading_enabled": True, "reason": "", "reset_kill_switch": False})

    if control.get("reset_kill_switch") and state["killed"]:
        state["killed"] = False
        control["reset_kill_switch"] = False
        save_json(CONTROL, control)
        journal("kill_switch_reset")

    # Marktdaten holen
    frames, prices = {}, {}
    for pair, sym in C.PAIRS.items():
        df = data.ohlc(pair, C.CANDLE_MINUTES)
        frames[sym] = strategy.indicators(df.iloc[:-1])  # nur fertige Kerzen
        prices[sym] = data.last_price(pair)

    def equity() -> float:
        return state["cash"] + sum(pos_value(p, prices[s]) for s, p in state["positions"].items())

    shorts = pr.get("shorts", False)
    charge_rollover(state)
    today = now().date().isoformat()
    if state["day"] != today:
        state["day"] = today
        state["day_start_equity"] = equity()
        journal("new_day", equity=round(equity(), 2))

    # 1) Not-Aus bei 15 % Gesamtverlust
    if not state["killed"] and equity() <= C.START_CAPITAL_EUR * (1 - C.MAX_DRAWDOWN_KILL):
        for sym in list(state["positions"]):
            sell(state, sym, prices[sym], "NOT-AUS (-15 %)")
        state["killed"] = True
        journal("kill_switch", equity=round(equity(), 2))
        alarm("NOT-AUS ausgelöst: 15 % Gesamtverlust erreicht, alles verkauft")

    # 2) Stops und Ausstiege
    for sym in list(state["positions"]):
        pos, last = state["positions"][sym], frames[sym].iloc[-1]
        if pos.get("side") == "short":
            if prices[sym] >= pos["stop"]:
                sell(state, sym, prices[sym], "Stop-Loss")
            elif strategy.wants_short(last) is False:
                sell(state, sym, prices[sym], "Abwärtstrend vorbei")
            else:
                pos["stop"] = min(pos["stop"], last["close"] + C.STOP_ATR_MULT * last["atr"])
        elif prices[sym] <= pos["stop"]:
            sell(state, sym, prices[sym], "Stop-Loss")
        elif strategy.wants_long(last) is False:
            sell(state, sym, prices[sym], "Trend vorbei")
        else:
            new_stop = last["close"] - C.STOP_ATR_MULT * last["atr"]
            if new_stop > pos["stop"]:
                pos["stop"] = new_stop
        if sym not in state["positions"]:
            state["last_exit_candle"][sym] = str(frames[sym].index[-1])

    # 3) Einstiege, nur wenn alle Sperren frei sind
    day_loss = 1 - equity() / state["day_start_equity"]
    news = load_json(NEWS, {"ampel": "gelb", "reason": "noch keine Einschätzung", "updated": None})
    ampel = news.get("ampel", "gelb")
    try:
        age_h = (now() - datetime.fromisoformat(news["updated"])).total_seconds() / 3600
    except Exception:
        age_h = None
    if ampel != "rot" and (age_h is None or age_h > NEWS_MAX_AGE_H):
        ampel = "gelb"
        news["reason"] = f"Ampel veraltet ({'unbekannt' if age_h is None else f'{age_h:.1f} h'} alt), daher vorsichtshalber Gelb. " + news.get("reason", "")
    size_factor = {"gruen": 1.0, "gelb": 0.5, "rot": 0.0}.get(ampel, 0.5)
    if state.get("ampel") != ampel:
        journal("ampel", ampel=ampel, reason=news.get("reason", ""))
        if ampel == "rot":
            alarm(f"Nachrichten-Ampel ROT: {news.get('reason', '')}")
    state["ampel"] = ampel
    state["ampel_reason"] = news.get("reason", "")

    blocked = []
    if ampel == "rot":
        blocked.append("Nachrichten-Ampel Rot")
    if state["killed"]:
        blocked.append("Not-Aus aktiv")
    if not control.get("trading_enabled", True):
        blocked.append(f"von Claude/Seli pausiert: {control.get('reason', '')}")
    if day_loss >= C.DAILY_LOSS_LIMIT:
        blocked.append(f"Tagesverlust {day_loss:.1%}")

    signals = {}
    for sym, df in frames.items():
        last = df.iloc[-1]
        sig = strategy.wants_long(last)
        short_sig = shorts and strategy.wants_short(last) is True
        signals[sym] = "short" if short_sig else sig
        if blocked or not (sig is True or short_sig) or sym in state["positions"]:
            continue
        if state["last_exit_candle"].get(sym) == str(df.index[-1]):
            continue  # nach Ausstieg nicht in derselben Tageskerze wieder rein
        # Gelb halbiert nur Käufe; Shorts in voller Größe (Seli, 23.12.2026). Rot sperrt oben alles.
        factor = 1.0 if (short_sig and sig is not True) else size_factor
        eur = strategy.position_size_eur(equity(), prices[sym], last["atr"], state["cash"]) * factor
        if eur < C.MIN_ORDER_EUR:
            eur = 0
        if eur > 0 and sig is True:
            buy(state, sym, prices[sym], eur, prices[sym] - C.STOP_ATR_MULT * last["atr"])
        elif eur > 0:
            open_short(state, sym, prices[sym], eur, prices[sym] + C.STOP_ATR_MULT * last["atr"])

    # Kurssprung gegenüber ca. 1 Stunde vorher (nur einmal, beim Tages-Bot)
    if name == "tages" and EQUITY.exists():
        rows = EQUITY.read_text().strip().splitlines()
        if len(rows) >= 5:
            hdr, old = rows[0].split(","), rows[-4].split(",")
            for sym, p in prices.items():
                col = f"{sym}_price"
                if col in hdr:
                    before = float(old[hdr.index(col)])
                    move = p / before - 1
                    if abs(move) >= PRICE_JUMP_ALARM:
                        alarm(f"Kurssprung {sym}: {move:+.1%} in ca. 1 Stunde ({before:,.2f} → {p:,.2f} €)")
    prev_blocked = state.get("blocked", [])
    if blocked and blocked != prev_blocked:
        alarm(f"Sperre aktiv: {', '.join(blocked)}")
    state["blocked"] = blocked

    eq = equity()
    new = not EQUITY.exists()
    with EQUITY.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["ts", "equity", "cash"] + [f"{s}_price" for s in prices])
        w.writerow([now().isoformat(timespec="seconds"), round(eq, 2), round(state["cash"], 2)]
                   + [round(p, 2) for p in prices.values()])

    state["last_run"] = now().isoformat(timespec="seconds")
    save_json(STATE, state)
    if "start_prices" not in state:
        state["start_prices"] = prices
        save_json(STATE, state)
    return {"label": pr["label"], "state": state, "prices": prices, "signals": signals, "blocked": blocked, "eq": eq}


def main() -> int:
    results, failed = [], False
    for name in PROFILES:
        try:
            results.append(run_profile(name))
        except Exception as e:
            failed = True
            journal("error", error=f"{PROFILES[name]['label']}: {e}", trace=traceback.format_exc()[-1500:])
            alarm(f"Fehler im Lauf: {e}")
            print(traceback.format_exc(), file=sys.stderr)
    global PREFIX
    PREFIX = ""
    try:
        lt = longterm.process(journal, alarm)
    except Exception as e:
        lt, failed = None, True
        journal("error", error=f"Langfrist-Depot: {e}", trace=traceback.format_exc()[-1500:])
        alarm(f"Fehler im Langfrist-Depot: {e}")
    if results:
        write_report(results, lt)
    write_alarm()
    return 1 if failed else 0


def write_alarm() -> None:
    if ALARMS:
        ALARM.write_text("Der Paper-Bot meldet:\n\n" + "\n".join(f"- {a}" for a in ALARMS)
                         + "\n\nClaude prüft das bei der nächsten Kontrolle (spätestens in 1 Stunde).\n\nStatus: https://github.com/seliyar/krypto-paper-bot/blob/main/REPORT.md\n")


def write_report(results: list[dict], lt=None) -> None:
    first = results[0]
    sp = first["state"].get("start_prices", first["prices"])
    hold = sum(first["prices"][s] / sp[s] for s in first["prices"]) / len(first["prices"]) - 1
    lines = ["# Status (Paper-Trading, Spielgeld)", "",
             f"Letzter Lauf: {first['state']['last_run']} UTC", "",
             "## Vergleich seit Start", "", "| Ansatz | Wert | Ergebnis |", "|---|---|---|"]
    for r in results:
        lines.append(f"| {r['label']} | {r['eq']:.2f} € | {r['eq'] / C.START_CAPITAL_EUR - 1:+.2%} |")
    if lt:
        ltq = lt["state"]["equity"]
        lines.append(f"| Langfrist-Depot (Claude) | {ltq:.2f} € | {ltq / longterm.START_CAPITAL_EUR - 1:+.2%} |")
    lines += [f"| Zum Vergleich: BTC/ETH 50/50 kaufen und halten (seit Start Tages-Bot) | – | {hold:+.2%} |", ""]
    st = first["state"]
    lines += [f"Nachrichten-Ampel: **{st['ampel'].upper()}** "
              f"({ {'gruen': 'normale Käufe', 'gelb': 'halbe Positionsgröße', 'rot': 'keine neuen Käufe'}[st['ampel']] })",
              f"Begründung: {st['ampel_reason']}"]
    for r in results:
        st, eq = r["state"], r["eq"]
        lines += ["", f"## {r['label']}", "",
                  f"Kontowert: **{eq:.2f} €** (Start {C.START_CAPITAL_EUR:.0f} €, {eq / C.START_CAPITAL_EUR - 1:+.2%}), "
                  f"Bargeld {st['cash']:.2f} €",
                  f"Sperren: {', '.join(r['blocked']) if r['blocked'] else 'keine'}", "",
                  "| Münze | Kurs € | Signal | Position | Stop € |", "|---|---|---|---|---|"]
        for sym, p in r["prices"].items():
            pos = st["positions"].get(sym)
            sig = {True: "Aufwärtstrend", False: "kein Trend", None: "zu wenig Daten",
                   "short": "Abwärtstrend (Short)"}[r["signals"][sym]]
            kind = "Short " if pos and pos.get("side") == "short" else ""
            lines.append(f"| {sym} | {p:,.2f} | {sig} | {f'{kind}{pos['units']:.6f}' if pos else '-'} | "
                         f"{f'{pos['stop']:,.2f}' if pos else '-'} |")
    if lt:
        lines += longterm.report_lines(lt)
    REPORT.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        journal("error", error=str(e), trace=traceback.format_exc()[-1500:])
        alarm(f"Fehler im Bot-Lauf: {e}")
        write_alarm()
        print(traceback.format_exc(), file=sys.stderr)
        sys.exit(1)
