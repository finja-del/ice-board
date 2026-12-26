# ICE-Monitor: Sammler

Speichert alle 15 Minuten Plan- und Livedaten aller ICE an den Bahnhöfen aus `bahnhoefe.csv`.
Läuft kostenlos über GitHub Actions in einem **öffentlichen** Repository. Die Daten landen im Branch `daten`.

## Einrichten

1. Im [DB API Marketplace](https://developers.deutschebahn.com) registrieren, eine Anwendung anlegen und die API **Timetables** (kostenloser Plan) abonnieren. Du bekommst Client-ID und API-Key.
2. In diesem Repository unter *Settings → Secrets and variables → Actions* zwei Secrets anlegen: `DB_CLIENT_ID` und `DB_API_KEY`. Nie in eine Datei schreiben.
3. Unter *Actions → Sammeln* auf *Run workflow* klicken. Danach läuft es von selbst. Ohne die Secrets sammelt der Lauf nichts und zeigt nur eine Warnung.

## Gut zu wissen

- Leeres `ist_an` heißt: Die Bahn hat nichts gemeldet. Das ist nicht dasselbe wie pünktlich.
- `max_verspaetung_an` ist der höchste Wert, den ein Lauf gesehen hat. Kurze Spitzen zwischen zwei Läufen fehlen.
- `gruende` enthält die Begründungscodes der Bahn, z. B. 43 = Verspätung eines vorausfahrenden Zuges.
- In dieses Repository gehören nur Fahrplandaten. Preise und deine Prüfungen bleiben lokal.

Tests: `python -m unittest discover tests`

Datenquelle: Deutsche Bahn AG, Timetables-API, CC BY 4.0
