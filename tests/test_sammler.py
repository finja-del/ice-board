"""Tests mit handgeschriebenem XML. Das sind keine echten Fahrten."""
import csv
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import regeln
import sammler

JETZT = datetime(2026, 12, 26, 14, 0)
BHF = {"1": "Stuttgart Hbf"}
PLAN = """<timetable station="Stuttgart Hbf">
<s id="-787-2612261221-3"><tl f="F" t="p" c="ICE" n="999"/>
 <ar pt="2612261410" ppth="Testanfang|Mannheim Hbf"/><dp pt="2612261414" ppth="Ulm Hbf|München Hbf"/></s>
<s id="55-2612261400-1"><tl c="RE" n="5"/><dp pt="2612261420" ppth="Ulm Hbf"/></s></timetable>"""


def live(inhalt):
    return f'<timetable><s id="-787-2612261221-3">{inhalt}</s><s id="unbekannt-2612261221-1"/></timetable>'


class Sammler(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ordner = tmp.name

    def lauf(self, xml):
        def holen(pfad):
            if pfad.startswith("fchg"):
                if isinstance(xml, Exception):
                    raise xml
                return ET.fromstring(xml)
            return ET.fromstring(PLAN) if pfad == "plan/1/261226/14" else None
        return sammler.lauf(self.ordner, BHF, JETZT, holen)

    def lesen(self, art):
        with (Path(self.ordner) / art / "2026-12-26.csv").open(encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_nur_ice_mit_laufweg(self):
        self.lauf("<timetable/>")
        (fahrt,), (halt,) = self.lesen("fahrten"), self.lesen("halte")
        self.assertEqual((fahrt["zug"], fahrt["start"], fahrt["ziel"]), ("ICE 999", "Testanfang", "München Hbf"))
        self.assertEqual(halt["plan_an"], "2026-12-26T14:10")
        self.assertEqual((halt["ist_an"], halt["max_verspaetung_an"]), ("", ""))  # unbekannt, nicht 0

    def test_hoechste_prognose_bleibt(self):
        self.lauf(live('<ar ct="2612261435"><m t="d" c="43"/></ar>'))
        self.lauf(live('<ar ct="2612261422"/>'))
        self.lauf("<timetable/>")
        (halt,) = self.lesen("halte")
        self.assertEqual((halt["ist_an"], halt["max_verspaetung_an"], halt["gruende"]),
                         ("2026-12-26T14:22", "25", "43"))

    def test_ausfall_und_ruecknahme(self):
        self.lauf(live('<ar cs="c"/><dp cs="c"/>'))
        self.assertEqual(self.lesen("halte")[0]["ausfall_an"], "1")
        self.lauf(live('<ar cs="p"/>'))
        halt = self.lesen("halte")[0]
        self.assertEqual((halt["ausfall_an"], halt["ausfall_ab"]), ("", "1"))

    def test_netzfehler_loescht_nichts(self):
        self.lauf(live('<ar ct="2612261435"/>'))
        ergebnis = self.lauf(OSError("weg"))
        self.assertEqual((ergebnis["live_bahnhoefe"], len(ergebnis["fehler"])), (0, 1))
        self.assertEqual(self.lesen("halte")[0]["max_verspaetung_an"], "25")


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
