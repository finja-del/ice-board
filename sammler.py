"""Sammelt Plan- und Livedaten aller ICE an den Bahnhöfen aus bahnhoefe.csv.

Quelle: Timetables-API der Deutschen Bahn (DB API Marketplace).
Zugangsdaten kommen aus den Umgebungsvariablen DB_CLIENT_ID und DB_API_KEY.

    python sammler.py [Datenordner]

Ergebnis pro Betriebstag: fahrten/JJJJ-MM-TT.csv und halte/JJJJ-MM-TT.csv
"""

import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://apis.deutschebahn.com/db-api-marketplace/apis/timetables/v1"
PAUSE = 1.2  # Sekunden je Anfrage, hält das Limit von 60 pro Minute ein
MAX_PLAN_ANFRAGEN = 150  # je Lauf; der erste Aufbau verteilt sich so auf mehrere Läufe
STUNDEN_ZURUECK = 6  # holt Planstunden nach, falls Läufe ausgefallen sind
STUNDEN_VORAUS = 24

FAHRT_FELDER = ["fahrt_id", "datum", "zug", "start", "ziel", "laufweg"]
HALT_FELDER = [
    "halt_id", "fahrt_id", "bahnhof", "eva",
    "plan_an", "plan_ab", "ist_an", "ist_ab",
    "max_verspaetung_an", "ausfall_an", "ausfall_ab", "gruende", "letzte_aenderung",
]


class ZugangFehler(Exception):
    pass


def zeit(wert):
    """'2612261430' -> datetime"""
    return datetime.strptime(wert, "%y%m%d%H%M") if wert else None


def iso(wert):
    return zeit(wert).isoformat(timespec="minutes") if wert else ""


def abrufen(pfad):
    """XML-Wurzel, oder None, wenn die API für diese Stunde keine Daten hat."""
    anfrage = urllib.request.Request(f"{API}/{pfad}", headers={
        "DB-Client-Id": os.environ["DB_CLIENT_ID"],
        "DB-Api-Key": os.environ["DB_API_KEY"],
        "Accept": "application/xml",
    })
    for versuch in range(3):
        time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(anfrage, timeout=30) as antwort:
                return ET.fromstring(antwort.read())
        except urllib.error.HTTPError as fehler:
            if fehler.code in (401, 403):
                raise ZugangFehler("Zugang abgelehnt: Client-ID, API-Key und Timetables-Abo prüfen.")
            if fehler.code in (404, 410):
                return None
            if versuch == 2:
                raise
            time.sleep(20 if fehler.code == 429 else 3)
        except (urllib.error.URLError, TimeoutError):
            if versuch == 2:
                raise
            time.sleep(3)


def fahrt_id(halt_id):
    """'-787-2612261221-11' -> '-787-2612261221' (die letzte Zahl ist die Haltnummer)"""
    return halt_id.rsplit("-", 1)[0]


def betriebstag(fid):
    return datetime.strptime(fid.rsplit("-", 1)[1][:6], "%y%m%d").date().isoformat()


def plan_lesen(wurzel, bahnhof, eva):
    """Alle ICE-Halte einer Planstunde als (Fahrt, Halt)."""
    for s in wurzel.findall("s"):
        tl = s.find("tl")
        if tl is None or tl.get("c") != "ICE":
            continue
        an, ab = s.find("ar"), s.find("dp")
        davor = an.get("ppth", "").split("|") if an is not None else []
        danach = ab.get("ppth", "").split("|") if ab is not None else []
        weg = [h for h in davor + [wurzel.get("station") or bahnhof] + danach if h]
        fid = fahrt_id(s.get("id"))
        fahrt = {
            "fahrt_id": fid, "datum": betriebstag(fid), "zug": f"ICE {tl.get('n')}",
            "start": weg[0], "ziel": weg[-1], "laufweg": "|".join(weg),
        }
        halt = dict.fromkeys(HALT_FELDER, "")
        halt.update({
            "halt_id": s.get("id"), "fahrt_id": fid, "bahnhof": bahnhof, "eva": eva,
            "plan_an": iso(an.get("pt")) if an is not None else "",
            "plan_ab": iso(ab.get("pt")) if ab is not None else "",
        })
        yield fahrt, halt


def aenderung_anwenden(halt, s, jetzt):
    """Überträgt Livedaten auf einen Halt.

    Ohne Meldung bleibt ist_an/ist_ab leer. Leer heißt unbekannt, nicht pünktlich.
    """
    vorher = dict(halt)
    for tag, seite in (("ar", "an"), ("dp", "ab")):
        e = s.find(tag)
        if e is None:
            continue
        if e.get("ct"):
            halt[f"ist_{seite}"] = iso(e.get("ct"))
        if e.get("cs"):
            halt[f"ausfall_{seite}"] = "1" if e.get("cs") == "c" else ""
    if halt["plan_an"] and halt["ist_an"]:
        delta = datetime.fromisoformat(halt["ist_an"]) - datetime.fromisoformat(halt["plan_an"])
        minuten = int(delta.total_seconds() // 60)
        bisher = halt["max_verspaetung_an"]
        halt["max_verspaetung_an"] = str(minuten if bisher == "" else max(int(bisher), minuten))
    codes = set(filter(None, halt["gruende"].split("|")))
    codes |= {m.get("c") for m in s.iter("m") if m.get("t") == "d" and m.get("c")}
    halt["gruende"] = "|".join(sorted(codes))
    if halt != vorher:
        halt["letzte_aenderung"] = jetzt.isoformat(timespec="minutes")


class Speicher:
    """Eine CSV je Betriebstag; lädt nur Tage, die gebraucht werden."""

    def __init__(self, ordner):
        self.ordner = Path(ordner)
        self.tage = {}

    def _pfad(self, art, tag):
        return self.ordner / art / f"{tag}.csv"

    def tag(self, tag):
        if tag not in self.tage:
            self.tage[tag] = {}
            for art, schluessel in (("fahrten", "fahrt_id"), ("halte", "halt_id")):
                pfad, zeilen = self._pfad(art, tag), {}
                if pfad.exists():
                    with pfad.open(encoding="utf-8", newline="") as f:
                        zeilen = {z[schluessel]: z for z in csv.DictReader(f)}
                self.tage[tag][art] = zeilen
        return self.tage[tag]

    def plan_eintragen(self, fahrt, halt):
        tag = self.tag(fahrt["datum"])
        tag["fahrten"].setdefault(fahrt["fahrt_id"], fahrt)
        tag["halte"].setdefault(halt["halt_id"], halt)

    def halt(self, halt_id):
        return self.tag(betriebstag(fahrt_id(halt_id)))["halte"].get(halt_id)

    def schreiben(self):
        for tag, inhalt in self.tage.items():
            for art, felder in (("fahrten", FAHRT_FELDER), ("halte", HALT_FELDER)):
                if not inhalt[art]:
                    continue
                pfad = self._pfad(art, tag)
                pfad.parent.mkdir(parents=True, exist_ok=True)
                neu = pfad.with_suffix(".tmp")
                with neu.open("w", encoding="utf-8", newline="") as f:
                    w = csv.DictWriter(f, felder, lineterminator="\n")
                    w.writeheader()
                    w.writerows(inhalt[art][k] for k in sorted(inhalt[art]))
                neu.replace(pfad)


def lauf(ordner, bahnhoefe, jetzt, holen=abrufen):
    """Ein Sammeldurchgang. Gibt eine Zusammenfassung zurück."""
    speicher = Speicher(ordner)
    status_pfad = Path(ordner) / "status.json"
    geholt = set(json.loads(status_pfad.read_text())["plan"]) if status_pfad.exists() else set()
    fehler, anfragen, ohne_plan = [], 0, set()

    stunden = [jetzt + timedelta(hours=h) for h in range(-STUNDEN_ZURUECK, STUNDEN_VORAUS + 1)]
    stunden.sort(key=lambda t: abs(t - jetzt))  # das Nächstliegende zuerst
    for t in stunden:
        for eva, name in bahnhoefe.items():
            marke = f"{eva}/{t:%y%m%d/%H}"
            if marke in geholt or (eva in ohne_plan and t > jetzt) or anfragen >= MAX_PLAN_ANFRAGEN:
                continue
            anfragen += 1
            try:
                wurzel = holen(f"plan/{marke}")
            except (OSError, ET.ParseError) as f:
                fehler.append(f"Plan {name} {t:%H} Uhr: {f}")
                continue
            if wurzel is None:
                if t > jetzt:
                    ohne_plan.add(eva)  # so weit im Voraus gibt es noch nichts
                    continue
            else:
                for fahrt, halt in plan_lesen(wurzel, name, eva):
                    speicher.plan_eintragen(fahrt, halt)
            geholt.add(marke)

    live = 0
    for eva, name in bahnhoefe.items():
        try:
            wurzel = holen(f"fchg/{eva}")
        except (OSError, ET.ParseError) as f:
            fehler.append(f"Live {name}: {f}")
            continue
        if wurzel is None:
            fehler.append(f"Live {name}: keine Daten")
            continue
        live += 1
        for s in wurzel.findall("s"):
            halt = speicher.halt(s.get("id"))
            if halt:
                aenderung_anwenden(halt, s, jetzt)

    speicher.schreiben()
    grenze = f"{jetzt - timedelta(days=2):%y%m%d}"
    geholt = sorted(m for m in geholt if m.split("/")[1] >= grenze)
    Path(ordner).mkdir(parents=True, exist_ok=True)
    status_pfad.write_text(json.dumps({"letzter_lauf": jetzt.isoformat(timespec="minutes"),
                                       "plan": geholt}, indent=0))
    return {"plan_anfragen": anfragen, "live_bahnhoefe": live, "fehler": fehler,
            "halte": sum(len(t["halte"]) for t in speicher.tage.values())}


def main():
    if not os.environ.get("DB_CLIENT_ID") or not os.environ.get("DB_API_KEY"):
        sys.exit("DB_CLIENT_ID und DB_API_KEY müssen gesetzt sein.")
    with (Path(__file__).parent / "bahnhoefe.csv").open(encoding="utf-8") as f:
        bahnhoefe = {z["eva"]: z["name"] for z in csv.DictReader(f)}
    jetzt = datetime.now(ZoneInfo("Europe/Berlin")).replace(tzinfo=None)
    try:
        ergebnis = lauf(sys.argv[1] if len(sys.argv) > 1 else "daten", bahnhoefe, jetzt)
    except ZugangFehler as f:
        sys.exit(str(f))
    for f in ergebnis["fehler"]:
        print("FEHLER", f)
    print(f"{ergebnis['halte']} Halte gespeichert, {ergebnis['plan_anfragen']} Plananfragen, "
          f"Livedaten von {ergebnis['live_bahnhoefe']}/{len(bahnhoefe)} Bahnhöfen")
    if ergebnis["live_bahnhoefe"] == 0:
        sys.exit("Keine Livedaten erhalten.")


if __name__ == "__main__":
    main()
