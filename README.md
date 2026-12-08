# watch: video's bekijken in Claude Code

Claude kan geen video afspelen. Deze skill zet een video om naar frames (losse beelden met tijdstip) en een transcript (gesproken tekst met tijdstip), zodat Claude Code de inhoud kan gebruiken als extra input.

Werkt met YouTube, Instagram en andere sites die yt-dlp ondersteunt, en met lokale videobestanden.

## Wat je nodig hebt

Draai Claude Code lokaal op je eigen computer. In een cloudomgeving is het netwerk vaak beperkt en werkt downloaden van YouTube of Instagram waarschijnlijk niet.

| Programma | Waarvoor | Installeren |
|---|---|---|
| Python 3 | draait het script | meestal al aanwezig |
| ffmpeg (met ffprobe) | frames maken | `brew install ffmpeg` (Mac) of `apt install ffmpeg` (Linux) |
| yt-dlp | video's van links ophalen | `brew install yt-dlp` of `pip install yt-dlp` |
| faster-whisper (optioneel) | transcript maken als de video geen ondertitels heeft | `pip install faster-whisper` |

## Installeren

In Claude Code:

```
/plugin marketplace add <jouw-gebruikersnaam>/<repo-naam>
/plugin install watch@watch-skill
```

## Gebruiken

Plak een link in Claude Code en vraag wat je wilt, bijvoorbeeld:

> Bekijk deze video en zet de stappen in een lijst: https://www.youtube.com/watch?v=...

Of draai het script zelf:

```bash
python3 plugins/watch/skills/watch/scripts/watch.py "<link of bestand>" --out ./watch_output
```

Opties: `--start`, `--end` (deel van de video), `--interval` (seconden tussen frames), `--max-frames`, `--lang nl,en`, `--transcribe auto|subs|whisper|none`, `--cookies-from-browser chrome`.

Uitvoer in `watch_output/`: `watch.md` (tijdlijn), `frames/`, `transcript.txt`.

## Beperkingen

- Frames zijn steekproeven (standaard ongeveer een per 5 seconden, maximaal 30). Tussen twee frames kan iets gemist zijn.
- Geluid zelf (muziek, toon) is niet beschikbaar, alleen de gesproken tekst.
- Zonder ondertitels en zonder faster-whisper is er geen transcript. Dat staat dan in `watch.md`.
- Video's achter een login (bijvoorbeeld privé-accounts op Instagram) kunnen mislukken. Probeer `--cookies-from-browser chrome`.
- Sites veranderen vaak. Werkt downloaden niet meer, update dan yt-dlp.

## Wat is getest

Getest: verwerken van een lokaal videobestand met ondertitels, deel van een video kiezen, ontbrekend bestand en ongeldig bereik, validatie van het plugin-formaat met `claude plugin validate`.

Niet getest: downloaden van YouTube of Instagram (niet bereikbaar vanuit de testomgeving) en transcriberen met faster-whisper.
