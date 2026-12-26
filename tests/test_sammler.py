"""Tests mit handgeschriebenen Antworten. Das sind keine echten Fahrten."""
import csv
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import regeln
import sammler

JETZT = datetime(2026, 12, 26, 14, 0, tzinfo=sammler.BERLIN)
BHF = {"2": "Stuttgart Hbf"}
NAMEN = {"1": "Testanfang", "2": "Stuttgart Hbf", "3": "Ulm Hbf", "4": "München Hbf"}


def eintrag(plan, zeit, art, via, kategorie="ICE", **extra):
    nummer = {"journeyNumber": 999}
    return {
        "evaNumber": "2", "timeSchedule": f"2026-12-26T{plan}:00+01:00", "time": f"2026-12-26T{zeit}:30+01:00",
        "timeType": art, "journeyInfo": {
            "origin": {"evaNumber": "1"}, "destination": {"evaNumber": "4"},
            "scheduledStartTime": "2026-12-26T12:21:00+01:00", "transportAtStart": nummer},
        "transport": {"category": kategorie, "via": [{"evaNumber": v} for v in via], **nummer}, **extra}


def antwort(tafel, *zeilen, **extra):
    return {tafel: list(zeilen), "stopPlaces": [
        {"evaNumber": e, "localizedNames": [{"name": n}]} for e, n in NAMEN.items()], **extra}


class Sammler(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ordner = tmp.name

    def lauf(self, an=None, ab=None, jetzt=JETZT, **extra):
        def holen(tafel, *_):
            zeile = an if tafel == "arrivals" else ab
            if isinstance(zeile, Exception):
                raise zeile
            return antwort(tafel, *([zeile] if zeile else []), **extra)
        return sammler.lauf(self.ordner, BHF, jetzt, holen)

    def lesen(self, art):
        with (Path(self.ordner) / art / "2026-12-26.csv").open(encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_ankunft_und_abfahrt_werden_ein_halt(self):
        self.lauf(eintrag("14:10", "14:10", "SCHEDULE", []), eintrag("14:14", "14:14", "SCHEDULE", ["3"]))
        (fahrt,), (halt,) = self.lesen("fahrten"), self.lesen("halte")
        self.assertEqual(fahrt["laufweg"], "Testanfang|Stuttgart Hbf|Ulm Hbf|München Hbf")
        self.assertEqual((halt["plan_an"], halt["plan_ab"]), ("2026-12-26T14:10", "2026-12-26T14:14"))
        self.assertEqual((halt["ist_an"], halt["max_verspaetung_an"]), ("", ""))  # unbekannt, nicht 0

    def test_nur_ice(self):
        self.assertEqual(self.lauf(eintrag("14:10", "14:10", "REAL", [], kategorie="RE"))["halte"], 0)

    def test_hoechste_prognose_bleibt(self):
        gruende = {"messages": {"risCauseCodes": [
            {"code": "43", "messageID": 7, "descriptions": [{"text": "Test"}]}]}}
        self.lauf(eintrag("14:10", "14:35", "PREVIEW", [], messages=[7]), **gruende)
        self.lauf(eintrag("14:10", "14:22", "REAL", []))
        (halt,) = self.lesen("halte")
        self.assertEqual((halt["prognose_an"][-5:], halt["ist_an"][-5:], halt["max_verspaetung_an"], halt["gruende"]),
                         ("14:35", "14:22", "25", "43"))

    def test_ausfall_und_ruecknahme(self):
        self.lauf(eintrag("14:10", "15:10", "PREVIEW", [], cancelled=True))
        halt = self.lesen("halte")[0]
        self.assertEqual((halt["ausfall_an"], halt["max_verspaetung_an"]), ("1", ""))
        self.lauf(eintrag("14:10", "14:10", "PREVIEW", []))
        self.assertEqual(self.lesen("halte")[0]["ausfall_an"], "")

    def test_netzfehler_loescht_nichts(self):
        self.lauf(eintrag("14:10", "14:35", "PREVIEW", []))
        ergebnis = self.lauf(OSError("weg"), OSError("weg"))
        self.assertFalse(ergebnis["erreicht"])
        self.assertEqual(self.lesen("halte")[0]["max_verspaetung_an"], "25")

    def test_gekuerzte_antwort_wird_halbiert(self):
        fenster = []

        def holen(tafel, eva, von, bis):
            fenster.append(bis - von)
            zu_lang = bis - von > timedelta(hours=1)
            return {"meta": {"truncatedTransportTypes": ["HIGH_SPEED_TRAIN"] if zu_lang else []}}
        antworten = list(sammler.tafel_holen("arrivals", "2", JETZT, JETZT + timedelta(hours=4), holen))
        self.assertEqual((len(antworten), len(fenster)), (4, 7))

    def test_zeitraeume(self):
        status = {}
        self.assertEqual(len(sammler.zeitraeume(status, JETZT, 0)), 3)
        status["live"] = JETZT.isoformat()
        self.assertEqual(len(sammler.zeitraeume(status, JETZT + timedelta(minutes=15), 0)), 1)
        spaeter = JETZT + timedelta(days=20)
        beginn = sammler.zeitraeume(status, spaeter, 0)[-1][0]
        self.assertEqual(beginn, spaeter - sammler.MAX_ZURUECK)


class Regeln(unittest.TestCase):
    def test_anschluss_erst_ab_minus_eins(self):
        an = datetime(2026, 12, 26, 14, 10)
        for minute, verpasst in ((14, False), (11, False), (10, False), (9, True)):
            self.assertEqual(regeln.anschluss_verpasst(an, an.replace(minute=minute)), verpasst)

    def test_schwellen(self):
        self.assertEqual(regeln.ausloeser(19), [])
        self.assertEqual(regeln.ausloeser(20), ["verspaetung"])
        self.assertEqual(regeln.ausloeser(59, international=True), [])
        self.assertEqual(regeln.ausloeser(None, ausfall=True, verpasst=True), ["ausfall", "anschluss"])


if __name__ == "__main__":
    unittest.main()
