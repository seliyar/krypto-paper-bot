# Krypto-Paper-Bot

Vier Ansätze mit **nur Spielgeld**, je 100 €: Tages-Bot (Regeln, Tageskerzen), schneller Bot (4-Stunden-Kerzen, Experiment), Short-Bot (Tages-Regeln plus Leerverkäufe im Abwärtstrend, ohne Hebel, Experiment seit 23.12.2026) und ein Langfrist-Depot, das Claude täglich abends nach Makro-Analyse prüft und führt (`LANGFRIST.md`, `THESEN.md`).

Der Kurzfrist-Bot nutzt echte Live-Kurse von Kraken für Bitcoin und Ethereum, sendet aber keine echten Orders. Es gibt hier keine API-Schlüssel und keinen Code für echte Orders.

- **Läuft:** alle 15 Minuten über GitHub Actions (`.github/workflows/bot.yml`)
- **Aktueller Stand:** [`REPORT.md`](REPORT.md)
- **Strategie:** Trendfolge auf Tageskerzen (Kurs über 50-Tage-Schnitt und 20-Tage-Schnitt über 50-Tage-Schnitt), Stop-Loss 2,5 × ATR, nachgezogen
- **Harte Grenzen** (`bot/config.py`): max. 2 % Risiko pro Trade, max. 50 % des Kontos pro Münze, Kaufpause ab −5 % am Tag, Not-Aus ab −15 % Gesamtverlust, kein Hebel
- **Pause/Not-Aus von Hand:** in `state/control.json` `trading_enabled` auf `false` setzen; nach einem Not-Aus mit `reset_kill_switch: true` wieder freigeben
- **Kontrollen:** Claude prüft stündlich nach `CONTROL.md`; bei Ungewöhnlichem öffnet der Bot sofort ein GitHub-Issue „Bot-Alarm“
- **Backtest:** `python backtest.py` (letzte 720 Tage von Kraken)

Keine Gewinngarantie. Vergangene Ergebnisse sagen nichts über die Zukunft.
