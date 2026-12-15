"""MCP-Server für die Kunden- und Bestelldaten eines fiktiven Malerbetriebs.

Sicherheitsregeln:
- Kein Tool nimmt SQL entgegen. Alle SQL-Befehle stehen fest in dieser Datei.
- Werte von außen gelangen nur als Parameter (?) in eine Abfrage, nie per f-String oder +.
- Eingaben werden vor dem Datenbankzugriff geprüft.
"""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

# Über MALER_DB kann eine andere Datei verwendet werden (nutzen die Tests).
DB_PFAD = Path(
    os.environ.get("MALER_DB", Path(__file__).resolve().parent / "malerbetrieb.db")
).resolve()

Status = Literal["offen", "in_bearbeitung", "erledigt", "storniert"]

# Welcher Status darf auf welchen folgen? erledigt und storniert sind endgültig.
ERLAUBTE_WECHSEL: dict[str, tuple[str, ...]] = {
    "offen": ("in_bearbeitung", "storniert"),
    "in_bearbeitung": ("erledigt", "storniert"),
    "erledigt": (),
    "storniert": (),
}

mcp = MCPServer("malerbetrieb")


@contextmanager
def datenbank() -> Iterator[sqlite3.Connection]:
    """Öffnet die Datenbank, speichert bei Erfolg, macht bei Fehlern alles rückgängig."""
    try:
        # mode=rw: eine fehlende Datei soll ein Fehler sein und nicht leer angelegt werden.
        db = sqlite3.connect(f"{DB_PFAD.as_uri()}?mode=rw", uri=True)
    except sqlite3.Error:
        raise ToolError(
            "Die Datenbank ist nicht erreichbar. Wurde 'python datenbank.py' ausgeführt?"
        ) from None
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            yield db
    except sqlite3.Error:
        # Keine internen Details der Datenbank nach außen geben.
        raise ToolError("Datenbankfehler. Es wurde nichts geändert.") from None
    finally:
        db.close()


def euro(cent: int) -> str:
    text = f"{cent // 100:,}".replace(",", ".")
    return f"{text},{cent % 100:02d} €"


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def kunde_suchen(
    suchbegriff: Annotated[
        str,
        Field(
            min_length=2,
            max_length=100,
            description=(
                "Teil des Kundennamens oder des Orts, z. B. 'Bergmann' oder 'Augsburg'. "
                "Nur das markante Wort angeben, ohne Anrede wie 'Herr' oder 'Frau'."
            ),
        ),
    ],
) -> str:
    """Sucht Kunden des Malerbetriebs nach Name oder Ort (Groß-/Kleinschreibung egal).

    Liefert Kunden-ID, Name, Ort, Telefon und E-Mail. Verwende dieses Tool immer zuerst,
    wenn der Nutzer einen Kunden beim Namen nennt und du dessen kunde_id brauchst.
    Rate nie eine kunde_id. Bei mehreren Treffern frage den Nutzer, wer gemeint ist.
    """
    begriff = suchbegriff.strip().casefold()
    if len(begriff) < 2:
        raise ToolError("Der Suchbegriff braucht mindestens 2 Zeichen (ohne Leerzeichen).")

    with datenbank() as db:
        # SQLites LIKE kennt bei Groß-/Kleinschreibung keine Umlaute, Pythons casefold schon.
        # instr() behandelt außerdem % und _ als normale Zeichen.
        db.create_function("casefold", 1, str.casefold, deterministic=True)
        zeilen = db.execute(
            """SELECT id, name, ort, telefon, email FROM kunden
               WHERE instr(casefold(name), ?) OR instr(casefold(ort), ?)
               ORDER BY name LIMIT 21""",
            (begriff, begriff),
        ).fetchall()

    if not zeilen:
        return f"Kein Kunde gefunden für {suchbegriff!r}. Versuche einen kürzeren Namensteil."
    text = "\n".join(
        f"kunde_id {z['id']}: {z['name']}, {z['ort']}, Tel. {z['telefon']}, {z['email']}"
        for z in zeilen[:20]
    )
    if len(zeilen) > 20:
        text += "\nEs gibt weitere Treffer. Bitte genauer suchen."
    return text


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def bestellungen_anzeigen(
    status: Annotated[
        Status | None,
        Field(description="Nur Bestellungen mit diesem Status. Weglassen für alle."),
    ] = None,
) -> str:
    """Zeigt Bestellungen (Aufträge) des Malerbetriebs, neueste zuerst, höchstens 100.

    Liefert bestellung_id, Datum, Kunde, Produkt oder Leistung, Menge, Summe und Status.
    Verwende es für Fragen wie 'Was ist noch offen?' und um die bestellung_id zu finden,
    bevor du bestellstatus_aendern aufrufst.
    Bedeutung der Status: offen = eingegangen, noch nicht begonnen; in_bearbeitung = läuft;
    erledigt = abgeschlossen; storniert = abgesagt.
    """
    with datenbank() as db:
        zeilen = db.execute(
            """SELECT b.id, b.datum, k.name AS kunde, p.name AS produkt, p.einheit,
                      b.menge, b.menge * b.einzelpreis_cent AS summe, b.status
               FROM bestellungen b
               JOIN kunden k ON k.id = b.kunde_id
               JOIN produkte p ON p.id = b.produkt_id
               WHERE ?1 IS NULL OR b.status = ?1
               ORDER BY b.datum DESC, b.id DESC LIMIT 100""",
            (status,),
        ).fetchall()

    if not zeilen:
        return "Keine Bestellungen gefunden."
    return "\n".join(
        f"bestellung_id {z['id']} | {z['datum']} | {z['kunde']} | "
        f"{z['menge']} x {z['produkt']} ({z['einheit']}) | {euro(z['summe'])} | {z['status']}"
        for z in zeilen
    )


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False,
        idempotent_hint=False, open_world_hint=False,
    )
)
def bestellung_anlegen(
    kunde_id: Annotated[
        int, Field(ge=1, description="ID des Kunden, vorher mit kunde_suchen ermitteln.")
    ],
    produkt: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100,
            description=(
                "Exakter Name des Produkts oder der Leistung, z. B. 'Wand streichen'. "
                "Ist der Name unbekannt, nennt die Fehlermeldung alle verfügbaren."
            ),
        ),
    ],
    menge: Annotated[
        int,
        Field(ge=1, le=10_000, description="Ganze Zahl in der Einheit des Produkts (m², Stück, Eimer ...)."),
    ],
) -> str:
    """Legt eine neue Bestellung mit Status 'offen' für einen bestehenden Kunden an.

    Der Preis kommt automatisch aus der Produkttabelle. Eine Bestellung enthält genau ein
    Produkt oder eine Leistung; bei mehreren Positionen das Tool je Position aufrufen.
    Nur aufrufen, wenn der Nutzer ausdrücklich etwas bestellen oder anlegen lassen will
    und Kunde, Produkt und Menge feststehen. Fehlende Angaben erfragen, nicht erfinden.
    Jeder Aufruf erzeugt eine neue Bestellung: nach einem Erfolg nicht wiederholen.
    """
    with datenbank() as db:
        kunde = db.execute("SELECT name FROM kunden WHERE id = ?", (kunde_id,)).fetchone()
        if kunde is None:
            raise ToolError(
                f"Es gibt keinen Kunden mit kunde_id {kunde_id}. Ermittle die ID mit kunde_suchen."
            )

        produkte = db.execute(
            "SELECT id, name, einheit, preis_cent FROM produkte ORDER BY name"
        ).fetchall()
        gesucht = produkt.strip().casefold()
        treffer = next((p for p in produkte if p["name"].casefold() == gesucht), None)
        if treffer is None:
            liste = "; ".join(f"{p['name']} ({p['einheit']}, {euro(p['preis_cent'])})" for p in produkte)
            raise ToolError(
                f"Unbekanntes Produkt {produkt!r}. Verfügbar: {liste}. "
                "Wenn nicht eindeutig ist, was gemeint ist, frage den Nutzer."
            )

        neue_id = db.execute(
            """INSERT INTO bestellungen (kunde_id, produkt_id, menge, einzelpreis_cent)
               VALUES (?, ?, ?, ?)""",
            (kunde_id, treffer["id"], menge, treffer["preis_cent"]),
        ).lastrowid

    return (
        f"Bestellung angelegt: bestellung_id {neue_id}, {kunde['name']}, "
        f"{menge} x {treffer['name']} ({treffer['einheit']}), "
        f"Summe {euro(menge * treffer['preis_cent'])}, Status offen."
    )


@mcp.tool(
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=True,
        idempotent_hint=False, open_world_hint=False,
    )
)
def bestellstatus_aendern(
    bestellung_id: Annotated[
        int, Field(ge=1, description="ID der Bestellung, zu finden mit bestellungen_anzeigen.")
    ],
    neuer_status: Annotated[Status, Field(description="Der Status, den die Bestellung bekommen soll.")],
) -> str:
    """Ändert den Status einer bestehenden Bestellung.

    Erlaubte Wechsel: offen -> in_bearbeitung oder storniert;
    in_bearbeitung -> erledigt oder storniert. erledigt und storniert sind endgültig.
    Ermittle die bestellung_id mit bestellungen_anzeigen und rate sie nie. Passen mehrere
    Bestellungen auf die Beschreibung des Nutzers, frage nach. Storniere nur auf
    ausdrücklichen Wunsch, denn das lässt sich nicht rückgängig machen.
    """
    with datenbank() as db:
        zeile = db.execute(
            "SELECT status FROM bestellungen WHERE id = ?", (bestellung_id,)
        ).fetchone()
        if zeile is None:
            raise ToolError(
                f"Es gibt keine Bestellung mit bestellung_id {bestellung_id}. "
                "Ermittle die ID mit bestellungen_anzeigen."
            )

        alt = zeile["status"]
        erlaubt = ERLAUBTE_WECHSEL[alt]
        if neuer_status not in erlaubt:
            hinweis = (
                f"Erlaubt ist: {' oder '.join(erlaubt)}." if erlaubt
                else "Dieser Status ist endgültig."
            )
            raise ToolError(
                f"Bestellung {bestellung_id} ist '{alt}' und kann nicht auf "
                f"'{neuer_status}' gesetzt werden. {hinweis}"
            )

        # "AND status = ?": greift nicht, falls jemand anderes den Status gerade geändert hat.
        geaendert = db.execute(
            "UPDATE bestellungen SET status = ? WHERE id = ? AND status = ?",
            (neuer_status, bestellung_id, alt),
        ).rowcount
        if geaendert != 1:
            raise ToolError(
                "Die Bestellung wurde gleichzeitig geändert. Prüfe sie mit bestellungen_anzeigen."
            )

    return f"Bestellung {bestellung_id}: {alt} -> {neuer_status}"


if __name__ == "__main__":
    # Bei stdio läuft das Protokoll über die Standardausgabe: hier kein print() verwenden.
    mcp.run()
