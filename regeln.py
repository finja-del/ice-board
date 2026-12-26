"""Fachliche Regeln: Wann gilt ein Anschluss als verpasst, eine Fahrt als unzuverlässig?"""

SCHWELLE_NATIONAL = 20
SCHWELLE_INTERNATIONAL = 60


def umsteigezeit(ankunft, abfahrt):
    """Minuten zwischen Ankunft des Zubringers und Abfahrt des Anschlusszugs."""
    return int((abfahrt - ankunft).total_seconds() // 60)


def anschluss_verpasst(ankunft_ist, abfahrt_ist):
    """Verpasst erst ab -1 Minute. 0 Minuten gilt noch als erreicht."""
    return umsteigezeit(ankunft_ist, abfahrt_ist) <= -1


def ausloeser(max_verspaetung_ziel, ausfall=False, verpasst=False, international=False):
    """Gründe, aus denen die Zugbindung aufgehoben wäre. Leere Liste = zuverlässig.

    max_verspaetung_ziel ist None, wenn die Bahn nichts gemeldet hat. Das löst nichts aus,
    ist aber auch kein Beleg für Pünktlichkeit: solche Fahrten getrennt ausweisen.
    """
    schwelle = SCHWELLE_INTERNATIONAL if international else SCHWELLE_NATIONAL
    gruende = []
    if max_verspaetung_ziel is not None and max_verspaetung_ziel >= schwelle:
        gruende.append("verspaetung")
    if ausfall:
        gruende.append("ausfall")
    if verpasst:
        gruende.append("anschluss")
    return gruende
