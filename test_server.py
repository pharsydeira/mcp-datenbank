"""Tests: startet server.py über stdio (wie Claude Code) mit einer Wegwerf-Datenbank.

    .venv\\Scripts\\python.exe -m unittest -v
"""

import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from datenbank import erstellen

SERVER = Path(__file__).resolve().parent / "server.py"


class ServerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.db = Path(ordner.name) / "test.db"
        erstellen(self.db)

    async def rufe(self, *aufrufe):
        """Führt (tool, argumente)-Paare aus und gibt [(ist_fehler, text), ...] zurück."""
        params = StdioServerParameters(
            command=sys.executable, args=[str(SERVER)],
            env={**os.environ, "MALER_DB": str(self.db)},
        )
        ergebnisse = []
        async with stdio_client(params) as (lesen, schreiben):
            async with ClientSession(lesen, schreiben) as sitzung:
                await sitzung.initialize()
                for tool, argumente in aufrufe:
                    r = await sitzung.call_tool(tool, argumente)
                    ergebnisse.append((r.is_error, "".join(c.text for c in r.content)))
        return ergebnisse

    def sql(self, befehl):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute(befehl).fetchone()[0]

    async def test_kunde_suchen(self):
        a, b, c = await self.rufe(
            ("kunde_suchen", {"suchbegriff": "bergm"}),
            ("kunde_suchen", {"suchbegriff": "ÖZDEMIR"}),
            ("kunde_suchen", {"suchbegriff": "gibtsnicht"}),
        )
        self.assertIn("Familie Bergmann", a[1])
        self.assertIn("Sabine Özdemir", b[1])
        self.assertIn("Kein Kunde", c[1])

    async def test_bestellungen_filtern(self):
        alle, offen, falsch = await self.rufe(
            ("bestellungen_anzeigen", {}),
            ("bestellungen_anzeigen", {"status": "offen"}),
            ("bestellungen_anzeigen", {"status": "kaputt"}),
        )
        self.assertEqual(len(alle[1].splitlines()), 9)
        self.assertEqual(len(offen[1].splitlines()), 4)
        self.assertTrue(falsch[0])

    async def test_bestellung_anlegen(self):
        [(fehler, text)] = await self.rufe(
            ("bestellung_anlegen", {"kunde_id": 3, "produkt": "tiefgrund", "menge": 2})
        )
        self.assertFalse(fehler, text)
        self.assertIn("43,80 €", text)
        self.assertEqual(self.sql("SELECT count(*) FROM bestellungen"), 10)

    async def test_ungueltige_bestellungen(self):
        ergebnisse = await self.rufe(
            ("bestellung_anlegen", {"kunde_id": 999, "produkt": "Tiefgrund", "menge": 2}),
            ("bestellung_anlegen", {"kunde_id": 1, "produkt": "Goldfarbe", "menge": 2}),
            ("bestellung_anlegen", {"kunde_id": 1, "produkt": "Tiefgrund", "menge": -5}),
            ("bestellung_anlegen", {"kunde_id": 1, "produkt": "Tiefgrund", "menge": 999999}),
            ("bestellung_anlegen", {"kunde_id": "abc", "produkt": "Tiefgrund", "menge": 2}),
        )
        self.assertTrue(all(fehler for fehler, _ in ergebnisse), ergebnisse)
        self.assertIn("Verfügbar:", ergebnisse[1][1])
        self.assertEqual(self.sql("SELECT count(*) FROM bestellungen"), 9)

    async def test_status_aendern(self):
        a, b, c = await self.rufe(
            ("bestellstatus_aendern", {"bestellung_id": 4, "neuer_status": "in_bearbeitung"}),
            ("bestellstatus_aendern", {"bestellung_id": 4, "neuer_status": "erledigt"}),
            ("bestellstatus_aendern", {"bestellung_id": 4, "neuer_status": "offen"}),
        )
        self.assertFalse(a[0], a[1])
        self.assertFalse(b[0], b[1])
        self.assertTrue(c[0])
        self.assertIn("endgültig", c[1])

    async def test_unbekannte_bestellung(self):
        [(fehler, text)] = await self.rufe(
            ("bestellstatus_aendern", {"bestellung_id": 999, "neuer_status": "storniert"})
        )
        self.assertTrue(fehler)
        self.assertIn("keine Bestellung", text)

    async def test_sql_injection(self):
        boese = "'; DROP TABLE kunden; --"
        ergebnisse = await self.rufe(
            ("kunde_suchen", {"suchbegriff": boese}),
            ("kunde_suchen", {"suchbegriff": "' OR '1'='1"}),
            ("kunde_suchen", {"suchbegriff": "%%"}),
            ("bestellungen_anzeigen", {"status": "offen' OR 1=1 --"}),
            ("bestellung_anlegen", {"kunde_id": 1, "produkt": boese, "menge": 1}),
            ("bestellstatus_aendern", {"bestellung_id": "1 OR 1=1", "neuer_status": "storniert"}),
        )
        for _, text in ergebnisse[:3]:
            self.assertIn("Kein Kunde", text)
        self.assertTrue(all(fehler for fehler, _ in ergebnisse[3:]), ergebnisse)
        self.assertEqual(self.sql("SELECT count(*) FROM kunden"), 6)
        self.assertEqual(self.sql("SELECT count(*) FROM bestellungen"), 9)


if __name__ == "__main__":
    unittest.main()
