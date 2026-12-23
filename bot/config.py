"""Feste Einstellungen und harte Risikogrenzen.

Diese Werte ändert nur ein Mensch (Seli) oder Claude nach Selis Okay.
Der Bot selbst liest sie nur.
"""

# Märkte (Kraken-Paarnamen) und wie sie im Log heißen
PAIRS = {
    "XBTEUR": "BTC",
    "ETHEUR": "ETH",
}

START_CAPITAL_EUR = 100.0   # 100 € Kurzfrist-Bot, 100 € Langfrist-Depot (bot/longterm.py)

# Kraken Spot, Taker-Gebühr in der niedrigsten Stufe (Stand Dez 2026: 0,40 %)
FEE_RATE = 0.004
# Angenommener Schlupf pro Order (Kurs bewegt sich zwischen Signal und Ausführung)
SLIPPAGE = 0.001

# Strategie: Trendfolge auf Tageskerzen
CANDLE_MINUTES = 1440
FAST_SMA = 20
SLOW_SMA = 50
ATR_PERIOD = 14
STOP_ATR_MULT = 2.5        # Anfangs-Stop = Einstieg - 2,5 x ATR (nachgezogen, nie gesenkt)

# ---- Harte Risikogrenzen ----
RISK_PER_TRADE = 0.02      # max. 2 % des Kontos Verlust bis zum Stop
MAX_POSITION_SHARE = 0.5   # max. 50 % des Kontos in einer Münze
DAILY_LOSS_LIMIT = 0.05    # ab -5 % an einem Tag: keine neuen Käufe bis morgen
MAX_DRAWDOWN_KILL = 0.15   # ab -15 % vom Startkapital: Not-Aus, alles verkaufen
MIN_ORDER_EUR = 10.0       # kleinere Orders lässt der Bot weg
LEVERAGE = 1               # kein Hebel; Leerverkäufe nur im Short-Experiment, voll mit Bargeld gedeckt

# Short-Experiment (Seli, 23.12.2026): Kosten für geliehene Coins, angelehnt an Kraken-Margin
MARGIN_OPEN_FEE = 0.0002     # 0,02 % beim Eröffnen
MARGIN_ROLLOVER_4H = 0.0002  # 0,02 % alle 4 Stunden, solange der Short offen ist
