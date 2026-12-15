"""Erstellt malerbetrieb.db mit erfundenen Beispieldaten.

    python datenbank.py          legt die Datenbank an (bricht ab, falls sie existiert)
    python datenbank.py --neu    löscht sie und baut sie neu auf
"""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

DB_PFAD = Path(__file__).resolve().parent / "malerbetrieb.db"

SCHEMA = """
CREATE TABLE kunden (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    ort     TEXT NOT NULL,
    telefon TEXT NOT NULL,
    email   TEXT NOT NULL
);

CREATE TABLE produkte (
    id         INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL UNIQUE,
    einheit    TEXT    NOT NULL,
    -- Preise in Cent, weil Kommazahlen Rundungsfehler verursachen
    preis_cent INTEGER NOT NULL CHECK (preis_cent >= 0)
);

CREATE TABLE bestellungen (
    id               INTEGER PRIMARY KEY,
    kunde_id         INTEGER NOT NULL REFERENCES kunden(id),
    produkt_id       INTEGER NOT NULL REFERENCES produkte(id),
    menge            INTEGER NOT NULL CHECK (menge BETWEEN 1 AND 10000),
    -- Preis zum Bestellzeitpunkt: spätere Preisänderungen ändern alte Bestellungen nicht
    einzelpreis_cent INTEGER NOT NULL CHECK (einzelpreis_cent >= 0),
    status           TEXT    NOT NULL DEFAULT 'offen'
                     CHECK (status IN ('offen', 'in_bearbeitung', 'erledigt', 'storniert')),
    datum            TEXT    NOT NULL DEFAULT (date('now', 'localtime'))
);
"""

KUNDEN = [
    (1, "Familie Bergmann", "Augsburg", "0821 555 0101", "bergmann@example.com"),
    (2, "Hausverwaltung Sonnenhof GmbH", "München", "089 555 0202", "info@sonnenhof.example"),
    (3, "Bäckerei Krümel", "Friedberg", "0821 555 0303", "kontakt@kruemel.example"),
    (4, "Sabine Özdemir", "Gersthofen", "0821 555 0404", "s.oezdemir@example.com"),
    (5, "Zahnarztpraxis Dr. Weiß", "Augsburg", "0821 555 0505", "praxis@weiss.example"),
    (6, "Thomas Bergmeier", "Dachau", "08131 555 0606", "t.bergmeier@example.com"),
]

PRODUKTE = [
    (1, "Innenwandfarbe weiß", "10-Liter-Eimer", 4990),
    (2, "Fassadenfarbe hellgrau", "12-Liter-Eimer", 8950),
    (3, "Holzlasur Eiche", "2,5-Liter-Dose", 3450),
    (4, "Tiefgrund", "5-Liter-Kanister", 2190),
    (5, "Raufasertapete", "Rolle", 890),
    (6, "Wand streichen", "m²", 1250),
    (7, "Fassade streichen", "m²", 2800),
    (8, "Tür lackieren", "Stück", 9500),
]

# id, kunde_id, produkt_id, menge, einzelpreis_cent, status, datum
BESTELLUNGEN = [
    (1, 1, 6, 85, 1250, "erledigt", "2026-10-06"),
    (2, 2, 7, 320, 2800, "in_bearbeitung", "2026-11-12"),
    (3, 3, 1, 6, 4990, "erledigt", "2026-11-20"),
    (4, 4, 8, 7, 9500, "offen", "2026-12-01"),
    (5, 5, 6, 140, 1250, "in_bearbeitung", "2026-12-03"),
    (6, 2, 2, 15, 8950, "offen", "2026-12-07"),
    (7, 6, 3, 4, 3450, "storniert", "2026-12-08"),
    (8, 1, 5, 24, 890, "offen", "2026-12-11"),
    (9, 5, 4, 3, 2190, "offen", "2026-12-14"),
]


def erstellen(pfad: Path) -> None:
    with closing(sqlite3.connect(pfad)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO kunden VALUES (?, ?, ?, ?, ?)", KUNDEN)
        db.executemany("INSERT INTO produkte VALUES (?, ?, ?, ?)", PRODUKTE)
        db.executemany(
            "INSERT INTO bestellungen VALUES (?, ?, ?, ?, ?, ?, ?)", BESTELLUNGEN
        )


if __name__ == "__main__":
    if DB_PFAD.exists():
        if "--neu" not in sys.argv:
            sys.exit(f"{DB_PFAD.name} existiert bereits. Zum Neuaufbau: python datenbank.py --neu")
        DB_PFAD.unlink()
    erstellen(DB_PFAD)
    print(f"{DB_PFAD} erstellt.")
