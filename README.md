# ICE-Monitor: Sammler

Speichert alle 15 Minuten Plan- und Livedaten aller ICE an den Bahnhöfen aus `bahnhoefe.csv`.
Läuft kostenlos über GitHub Actions in einem **öffentlichen** Repository. Die Daten landen im Branch `daten`.

## Einrichten

1. Im [DB API Marketplace](https://developers.deutschebahn.com) registrieren, eine Anwendung anlegen und die API **OpenBoards** (kostenloser Plan) abonnieren. Du bekommst Client-ID und API-Key. Die frühere Timetables-API nimmt keine neuen Abos mehr an und soll Mitte 2027 abgeschaltet werden.
2. In diesem Repository unter *Settings → Secrets and variables → Actions* zwei Secrets anlegen: `DB_CLIENT_ID` und `DB_API_KEY`. Nie in eine Datei schreiben.
3. Unter *Actions → Sammeln* auf *Run workflow* klicken. Mit `6` im Eingabefeld lädt der erste Lauf auch die letzten sechs Tage nach. Danach läuft es von selbst. Ohne die Secrets sammelt der Lauf nichts und zeigt nur eine Warnung.

## Gut zu wissen

- `ist_*` ist die gemeldete tatsächliche Zeit, `prognose_*` die letzte Vorhersage. Sind beide leer, hat die Bahn nichts gemeldet. Das ist nicht dasselbe wie pünktlich.
- `max_verspaetung_an` ist der höchste Wert, den ein Lauf gesehen hat. Kurze Spitzen zwischen zwei Läufen fehlen, bei nachgeladenen Tagen alle früheren Prognosen (erkennbar an `erst_gesehen`).
- `gruende` enthält die Begründungscodes der Bahn, die Texte stehen in `gruende.json`.
- Bahnhöfe im Ausland (Salzburg, Wien, Zürich) liefert OpenBoards nicht.
- In dieses Repository gehören nur Fahrplandaten. Preise und deine Prüfungen bleiben lokal.

Tests: `python -m unittest discover tests`

Datenquelle: Deutsche Bahn AG, OpenBoards-API
