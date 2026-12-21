# Anleitung: tägliche Langfrist-Analyse, abends (Claude)

Ziel: 100 € Spielgeld über Wochen bis Monate anlegen, auf Grundlage der großen Zusammenhänge. Echtgeld nur nach Selis ausdrücklicher Freigabe.

1. Stand lesen: `REPORT.md`, `state/longterm.json`, `THESEN.md` (frühere Thesen), `logs/longterm_trades.csv`.
2. Recherche per Websuche (Quellen notieren):
   - Zinsen und Liquidität: Fed, EZB, Inflation, Arbeitsmarkt, Dollar
   - Politik/Geopolitik: USA, EU, China, Konflikte, Wahlen, Handelsstreit
   - Regulierung: MiCA, US-Gesetze (z. B. Clarity Act), SEC, Steuern
   - Geldflüsse: Spot-ETF-Zu-/Abflüsse, Firmen-Treasuries, Stablecoin-Angebot
   - Branchenereignisse: Fusionen, Übernahmen, Hacks, Insolvenzen, Netzwerk-Upgrades
   - Kursstruktur: Trend auf Wochen-/Monatssicht, Abstand zu Hochs/Tiefs
3. Für jede bestehende Position: Gilt die These noch? Ist die Ausstiegsbedingung eingetreten? Dann verkaufen. Stop ggf. nachziehen (nie senken).
4. Neue Käufe nur mit klarer These. Erlaubt: Münzen mit EUR-Paar auf Kraken (z. B. XBTEUR, ETHEUR, SOLEUR). Kein Hebel.
   Grenzen (werden vom Bot erzwungen): max. 40 % des Depots je Münze, Stop Pflicht und höchstens 25 % unter Kurs, Depot-Verlustgrenze −20 %.
   Bargeld halten ist eine gültige Entscheidung.
5. Aufträge in `state/longterm_orders.json` schreiben (Format siehe `bot/longterm.py`). Der Bot führt sie beim nächsten Lauf (≤15 Min) aus.
6. `THESEN.md` oben ergänzen: Datum, Lagebild (3–5 Sätze), Entscheidung je Münze mit „Kauf/Halten/Verkauf, weil …“, „Ausstieg, wenn …“, Quellen. Rückblick: Wie gut lagen die letzten Thesen?
7. Committen, pushen. Seli nur bei geänderter These, Entscheidung oder Auftrag sofort berichten (Deutsch, unter 120 Wörter); sonst eine Zeile unter „Tägliche Prüfungen“ in THESEN.md. Sonntags Wochenrückblick. Keine Gewinnversprechen.

**Jeder Bericht an Seli enthält den Link zu REPORT.md:** https://github.com/seliyar/krypto-paper-bot/blob/main/REPORT.md (Seli schließt GitHub auf dem Arbeitslaptop jedes Mal).
