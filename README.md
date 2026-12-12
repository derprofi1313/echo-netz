# ECHO-Netz

Lernt aus Chat-Reaktionen und Zuschauer-Clips, welche Stream-Momente viral gehen.
Läuft auf dem Linux-PC mit der RTX 5070. Nur Kanäle und Konten **mit Erlaubnis** (`config/allowlist.json`).

## Installation (ein Befehl, kein sudo)

```bash
curl -fsSL https://raw.githubusercontent.com/derprofi1313/echo-netz/main/install.sh | bash
```

Danach läuft alles von selbst: Datensammler alle 3 Stunden, Updates von GitHub jede Stunde.

Am Ende zeigt der Installer direkt die **Live-Ausgabe** des ersten Sammellaufs (Strg+C beendet nur die Anzeige).

## Befehle (optional)

```bash
~/echo-netz/run.sh live      # Live-Ausgabe: was gerade passiert (Fortschrittsbalken, Fehler)
~/echo-netz/run.sh watch     # Übersicht, aktualisiert sich alle 2 s
~/echo-netz/run.sh status    # was wurde gesammelt
~/echo-netz/run.sh doctor    # Selbsttest (Grafikkarte, ffmpeg, Speicher)
~/echo-netz/run.sh collect   # Sammler sofort starten
~/echo-netz/uninstall.sh     # entfernen (Daten bleiben)
```

Log-Datei: `~/echo-netz-data/logs/echo.log`

## Stand
- ✅ Installation, Auto-Update, Datensammler (VOD 360p, komplettes Chat-Replay ohne Namen, Zuschauer-Clips, TikTok-Zahlen)
- ⏳ Merkmale, Netz, Training, Export zur Clip-Zentrale – kommen per Auto-Update
