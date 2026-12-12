# ECHO-Netz

Lernt aus Chat-Reaktionen und Zuschauer-Clips, welche Stream-Momente viral gehen.
Läuft auf dem Linux-PC mit der RTX 5070. Nur Kanäle und Konten **mit Erlaubnis** (`config/allowlist.json`).

## Installation (ein Befehl, kein sudo)

```bash
curl -fsSL https://raw.githubusercontent.com/derprofi1313/echo-netz/main/install.sh | bash
```

Danach läuft alles von selbst:
- **Datensammler** alle 3 h: VODs (360p), komplettes Chat-Replay (Chatter nur anonymisiert), Zuschauer-Clips
- **GPU-Arbeit** (alle 20 min geprüft): Merkmale (Whisper, AST, E5, SigLIP) → Labels aus dem Chat-Echo → Training ab 20 Streams → Bewertung
- **Spiele-Wächter**: sobald gespielt wird, stoppt die GPU-Arbeit sofort und macht danach am Checkpoint weiter
- **Updates** von GitHub jede Stunde (mit Rückfall auf die alte Version, wenn etwas schiefgeht)
- Der Datenordner landet automatisch auf der Linux-Partition mit dem meisten Platz

Am Ende zeigt der Installer direkt die **Live-Ausgabe** des ersten Sammellaufs (Strg+C beendet nur die Anzeige).

## Befehle (optional)

```bash
~/echo-netz/run.sh live      # Live-Ausgabe: was gerade passiert (Fortschrittsbalken, Fehler)
~/echo-netz/run.sh watch     # Übersicht, aktualisiert sich alle 2 s
~/echo-netz/run.sh status    # was wurde gesammelt
~/echo-netz/run.sh doctor    # Selbsttest (Grafikkarte, ffmpeg, Speicher)
~/echo-netz/run.sh pause 2h  # GPU-Arbeit pausieren (passiert beim Zocken auch automatisch)
~/echo-netz/run.sh pause aus # Pause aufheben
~/echo-netz/run.sh collect   # Sammler sofort starten
~/echo-netz/uninstall.sh     # entfernen (Daten bleiben)
```

Log-Datei: `~/echo-netz-data/logs/echo.log`

## Einstellungen
`~/echo-netz-data/settings.json` (bzw. im gewählten Datenordner): `gpu_mode` = `idle` (immer, außer beim Zocken), `night` (nur 1–9 Uhr) oder `off`; `rate_day` = Download-Limit tagsüber.

## Stand
- ✅ Installation, Auto-Update, Datensammler, Merkmale, Labels, EchoNet (17 Mio. Parameter), Training, Bewertung gegen Heuristik
- ⏳ Modell zurück in die Clip-Zentrale (Windows), TikTok-Feinabstimmung (Schnittgrenzen, Viral-Prognose)
