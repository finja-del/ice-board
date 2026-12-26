"""Sammelt Plan- und Livedaten aller ICE an den Bahnhöfen aus bahnhoefe.csv.

Quelle: OpenBoards-API der Deutschen Bahn (DB API Marketplace).
Zugangsdaten kommen aus den Umgebungsvariablen DB_CLIENT_ID und DB_API_KEY.

    python sammler.py [Datenordner] [--tage-zurueck N]

Ergebnis pro Betriebstag: fahrten/JJJJ-MM-TT.csv und halte/JJJJ-MM-TT.csv
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://apis.deutschebahn.com/db-api-marketplace/apis/open-boards/v1"
BERLIN = ZoneInfo("Europe/Berlin")
PAUSE = 0.15  # Sekunden je Anfrage; erlaubt sind 10 Anfragen pro Sekunde
FENSTER = timedelta(hours=4)  # die API erlaubt höchstens 8 Stunden
KLEINSTES_FENSTER = timedelta(minutes=30)
LIVE_ZURUECK, LIVE_VORAUS = timedelta(hours=2), timedelta(hours=4)
PLAN_VORAUS = timedelta(hours=25)
MAX_ZURUECK = timedelta(days=6, hours=12)  # ab 7 Tagen lehnt die API ab

FAHRT_FELDER = ["fahrt_id", "datum", "zug", "start", "ziel", "laufweg"]
HALT_FELDER = [
    "halt_id", "fahrt_id", "bahnhof", "eva",
    "plan_an", "prognose_an", "ist_an", "max_verspaetung_an", "ausfall_an",
    "plan_ab", "prognose_ab", "ist_ab", "ausfall_ab",
    "zusatzhalt", "gruende", "stoerungen", "erst_gesehen", "letzte_aenderung",
]


class ZugangFehler(Exception):
    pass


def zeit(wert):
    return datetime.fromisoformat(wert)


def lokal(t):
    return t.astimezone(BERLIN).strftime("%Y-%m-%dT%H:%M")


def abrufen(tafel, eva, von, bis):
    """Antwort der API für 'departures' oder 'arrivals', None bei 404."""
    koerper = json.dumps({
        "stopPlaceOrStation": {"evaNumbers": [eva]},
        "timeWindow": {"timeStart": von.isoformat(timespec="seconds"),
                       "timeEnd": bis.isoformat(timespec="seconds")},
        "maxViaStops": 100,
        "maxEntriesPerTransportType": 50,
        "languages": ["deu"],
    }).encode()
    anfrage = urllib.request.Request(f"{API}/{tafel}", data=koerper, method="POST", headers={
        "DB-Client-Id": os.environ["DB_CLIENT_ID"],
        "DB-Api-Key": os.environ["DB_API_KEY"],
        "Accept": "application/json",
        "Content-Type": "application/json",
    })
    for versuch in range(3):
        time.sleep(PAUSE)
        try:
            with urllib.request.urlopen(anfrage, timeout=30) as antwort:
                return json.load(antwort)
        except urllib.error.HTTPError as fehler:
            if fehler.code in (401, 403):
                raise ZugangFehler("Zugang abgelehnt: Client-ID, API-Key und OpenBoards-Abo prüfen.")
            if fehler.code == 404:
                return None
            if fehler.code < 500 and fehler.code != 429:
                raise OSError(f"HTTP {fehler.code}: {fehler.read(300).decode(errors='replace')}")
            if versuch == 2:
                raise
            time.sleep(15 if fehler.code == 429 else 3)
        except (urllib.error.URLError, TimeoutError):
            if versuch == 2:
                raise
            time.sleep(3)


def tafel_holen(tafel, eva, von, bis, holen):
    """Alle Antworten für den Zeitraum. Abgeschnittene Fenster werden halbiert."""
    offen = []
    while von < bis:
        offen.append((von, min(von + FENSTER, bis)))
        von += FENSTER
    while offen:
        a, b = offen.pop()
        antwort = holen(tafel, eva, a, b)
        if antwort is None:
            continue
        gekuerzt = antwort.get("meta", {}).get("truncatedTransportTypes", [])
        if "HIGH_SPEED_TRAIN" in gekuerzt and b - a > KLEINSTES_FENSTER:
            mitte = a + (b - a) / 2
            offen += [(a, mitte), (mitte, b)]
            continue
        yield antwort


def meldungen(antwort):
    """messageID -> (Spalte, Wert) für Verspätungsgründe und Störungen."""
    m = antwort.get("messages", {})
    gruende = {c["messageID"]: ("gruende", c["code"]) for c in m.get("risCauseCodes", [])}
    texte = {c["code"]: c["descriptions"][0]["text"]
             for c in m.get("risCauseCodes", []) if c.get("descriptions")}
    stoerungen = {d["messageID"]: ("stoerungen", d["cause"])
                  for d in m.get("disruptions", []) if d.get("cause") and "messageID" in d}
    return gruende | stoerungen, texte


def eintraege(antwort, tafel):
    """ICE-Halte einer Antwort als (Fahrt, Halt-Teil). Teil = nur Ankunft oder nur Abfahrt."""
    namen = {s["evaNumber"]: s["localizedNames"][0]["name"]
             for s in antwort.get("stopPlaces", []) if s.get("localizedNames")}
    verweise, _ = meldungen(antwort)
    seite = "an" if tafel == "arrivals" else "ab"
    for e in antwort.get(tafel, []):
        zug, info = e["transport"], e["journeyInfo"]
        if zug.get("category") != "ICE":
            continue
        if (zug.get("replacementTransport") or {}).get("realType") == "BUS":
            continue
        start = zeit(info["scheduledStartTime"]).astimezone(BERLIN)
        # Die Zugnummer kann unterwegs wechseln; die am Start bleibt gleich.
        nummer = info.get("transportAtStart", {}).get("journeyNumber", zug["journeyNumber"])
        fid = f"{nummer}-{start:%y%m%d%H%M}"
        via = [v["evaNumber"] for v in zug.get("via", []) if not v.get("additional")]
        hier = e["evaNumber"]
        if tafel == "arrivals":  # nennt den nächstgelegenen Halt zuerst
            weg = [info["origin"]["evaNumber"], *reversed(via), hier]
        else:
            weg = [hier, *via, info["destination"]["evaNumber"]]
        weg = [namen.get(h, h) for i, h in enumerate(weg) if i == 0 or h != weg[i - 1]]
        fahrt = {
            "fahrt_id": fid, "datum": start.date().isoformat(), "zug": f"ICE {zug['journeyNumber']}",
            "start": namen.get(info["origin"]["evaNumber"], info["origin"]["evaNumber"]),
            "ziel": namen.get(info["destination"]["evaNumber"], info["destination"]["evaNumber"]),
            "laufweg": "|".join(weg),
        }
        plan, aktuell, art = zeit(e["timeSchedule"]), zeit(e["time"]), e["timeType"]
        teil = {
            "halt_id": f"{fid}-{hier}", "fahrt_id": fid, "eva": hier,
            "bahnhof": namen.get(hier, hier), f"plan_{seite}": lokal(plan),
            f"ausfall_{seite}": "1" if e.get("cancelled") else "",
        }
        # SCHEDULE heißt: keine Livemeldung. Dann bleibt es leer, statt "pünktlich" zu behaupten.
        if art in ("PREVIEW", "REAL") and not e.get("cancelled"):
            teil["ist_" + seite if art == "REAL" else "prognose_" + seite] = lokal(aktuell)
            if seite == "an":
                teil["max_verspaetung_an"] = int((aktuell - plan).total_seconds() // 60)
        if e.get("additional"):
            teil["zusatzhalt"] = "1"
        for ref in e.get("messages", []):
            if ref in verweise:
                spalte, wert = verweise[ref]
                teil.setdefault(spalte, set()).add(wert)
        yield fahrt, teil


def laufweg_verbinden(alt, neu):
    """Setzt Wege zusammen, die sich überlappen: A|B + B|C -> A|B|C."""
    a, b = alt.split("|"), neu.split("|")
    if set(b) <= set(a):
        return alt
    if set(a) <= set(b):
        return neu
    for vorn, hinten in ((a, b), (b, a)):
        if hinten[0] in vorn:
            return "|".join(vorn[:vorn.index(hinten[0])] + hinten)
    return alt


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

    def eintragen(self, fahrt, teil, jetzt):
        tag = self.tag(fahrt["datum"])
        alt = tag["fahrten"].setdefault(fahrt["fahrt_id"], fahrt)
        alt["laufweg"] = laufweg_verbinden(alt["laufweg"], fahrt["laufweg"])

        halt = tag["halte"].get(teil["halt_id"])
        if halt is None:
            halt = tag["halte"][teil["halt_id"]] = dict.fromkeys(HALT_FELDER, "")
            halt["erst_gesehen"] = lokal(jetzt)
        vorher = dict(halt)
        for feld, wert in teil.items():
            if isinstance(wert, set):
                halt[feld] = "|".join(sorted(wert | set(filter(None, halt[feld].split("|")))))
            elif feld == "max_verspaetung_an":  # die höchste je gesehene Prognose bleibt stehen
                halt[feld] = str(wert if halt[feld] == "" else max(int(halt[feld]), wert))
            else:
                halt[feld] = wert
        if halt != vorher:
            halt["letzte_aenderung"] = lokal(jetzt)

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


def zeitraeume(status, jetzt, tage_zurueck):
    """Was dieser Lauf abfragt: immer live, stündlich den Plan, täglich die Nachlese."""
    liste = [(jetzt - LIVE_ZURUECK, jetzt + LIVE_VORAUS)]
    if "plan" not in status or jetzt - zeit(status["plan"]) >= timedelta(minutes=55):
        liste.append((jetzt + LIVE_VORAUS, jetzt + PLAN_VORAUS))
        status["plan"] = jetzt.isoformat()
    heute = jetzt.date().isoformat()
    luecke = "live" in status and jetzt - zeit(status["live"]) > LIVE_ZURUECK
    if tage_zurueck or luecke or status.get("nachlese") != heute:
        beginn = (jetzt - timedelta(days=max(tage_zurueck, 1))).replace(hour=0, minute=0)
        if luecke:
            beginn = min(beginn, zeit(status["live"]) - LIVE_ZURUECK)
        liste.append((max(beginn, jetzt - MAX_ZURUECK), jetzt - LIVE_ZURUECK))
        status["nachlese"] = heute
    return liste


def lauf(ordner, bahnhoefe, jetzt, holen=abrufen, tage_zurueck=0):
    """Ein Sammeldurchgang. Gibt eine Zusammenfassung zurück."""
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    speicher, status_pfad, gruende_pfad = Speicher(ordner), ordner / "status.json", ordner / "gruende.json"
    status = json.loads(status_pfad.read_text()) if status_pfad.exists() else {}
    gruende = json.loads(gruende_pfad.read_text(encoding="utf-8")) if gruende_pfad.exists() else {}
    neuer_status = dict(status)
    fehler, erreicht, gesehen = [], set(), set()

    for von, bis in zeitraeume(neuer_status, jetzt, tage_zurueck):
        for eva, name in bahnhoefe.items():
            for tafel in ("arrivals", "departures"):
                try:
                    for antwort in tafel_holen(tafel, eva, von, bis, holen):
                        erreicht.add(eva)
                        gruende |= meldungen(antwort)[1]
                        for fahrt, teil in eintraege(antwort, tafel):
                            speicher.eintragen(fahrt, teil, jetzt)
                            gesehen.add(teil["halt_id"])
                except (OSError, ValueError, KeyError) as f:
                    fehler.append(f"{name} ({eva}) {tafel}: {type(f).__name__} {f}")

    speicher.schreiben()
    gruende_pfad.write_text(json.dumps(gruende, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    if erreicht:  # nach einem Totalausfall holt der nächste Lauf alles nach
        neuer_status["live"] = jetzt.isoformat()
        status_pfad.write_text(json.dumps(neuer_status, indent=0))
    return {"halte": len(gesehen), "erreicht": erreicht, "fehler": fehler}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ordner", nargs="?", default="daten")
    p.add_argument("--tage-zurueck", type=int, default=0, choices=range(7))
    args = p.parse_args()
    if not os.environ.get("DB_CLIENT_ID") or not os.environ.get("DB_API_KEY"):
        sys.exit("DB_CLIENT_ID und DB_API_KEY müssen gesetzt sein.")
    with (Path(__file__).parent / "bahnhoefe.csv").open(encoding="utf-8") as f:
        bahnhoefe = {z["eva"]: z["name"] for z in csv.DictReader(f)}
    jetzt = datetime.now(BERLIN).replace(second=0, microsecond=0)
    try:
        ergebnis = lauf(args.ordner, bahnhoefe, jetzt, tage_zurueck=args.tage_zurueck)
    except ZugangFehler as f:
        sys.exit(str(f))
    for f in ergebnis["fehler"]:
        print("FEHLER", f)
    print(f"{ergebnis['halte']} ICE-Halte aktualisiert, "
          f"{len(ergebnis['erreicht'])}/{len(bahnhoefe)} Bahnhöfe erreicht")
    if not ergebnis["erreicht"]:
        sys.exit("Keine Daten erhalten.")


if __name__ == "__main__":
    main()
