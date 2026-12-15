"""MCP server for the customer and order data of a fictional painting company.

Security rules:
- No tool accepts SQL. All SQL statements are hard-coded in this file.
- External values only enter a query as parameters (?), never via f-string or +.
- Inputs are validated before the database is accessed.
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

# MALER_DB can point to a different file (used by the tests).
DB_PFAD = Path(
    os.environ.get("MALER_DB", Path(__file__).resolve().parent / "malerbetrieb.db")
).resolve()

Status = Literal["offen", "in_bearbeitung", "erledigt", "storniert"]

# Which status may follow which? erledigt (done) and storniert (cancelled) are final.
ERLAUBTE_WECHSEL: dict[str, tuple[str, ...]] = {
    "offen": ("in_bearbeitung", "storniert"),
    "in_bearbeitung": ("erledigt", "storniert"),
    "erledigt": (),
    "storniert": (),
}

mcp = MCPServer("malerbetrieb")


@contextmanager
def datenbank() -> Iterator[sqlite3.Connection]:
    """Opens the database, commits on success, rolls everything back on errors."""
    try:
        # mode=rw: a missing file should be an error instead of being created empty.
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
        # Do not expose internal database details.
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
                "Part of the customer name or city, e.g. 'Bergmann' or 'Augsburg'. "
                "Pass only the distinctive word, without a title like 'Herr' or 'Frau'."
            ),
        ),
    ],
) -> str:
    """Searches the painting company's customers by name or city (case-insensitive).

    Returns customer ID, name, city, phone and email. Always use this tool first when the
    user names a customer and you need their kunde_id.
    Never guess a kunde_id. If there are several matches, ask the user which one is meant.
    """
    begriff = suchbegriff.strip().casefold()
    if len(begriff) < 2:
        raise ToolError("Der Suchbegriff braucht mindestens 2 Zeichen (ohne Leerzeichen).")

    with datenbank() as db:
        # SQLite's LIKE is not case-insensitive for umlauts, Python's casefold is.
        # instr() also treats % and _ as ordinary characters.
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
        Field(description="Only orders with this status. Omit for all."),
    ] = None,
) -> str:
    """Lists the painting company's orders (jobs), newest first, at most 100.

    Returns bestellung_id, date, customer, product or service, quantity, total and status.
    Use it for questions like 'What is still open?' and to find the bestellung_id
    before calling bestellstatus_aendern.
    Meaning of the statuses: offen = received, not started yet; in_bearbeitung = in progress;
    erledigt = completed; storniert = cancelled.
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
        int, Field(ge=1, description="Customer ID, look it up with kunde_suchen first.")
    ],
    produkt: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100,
            description=(
                "Exact name of the product or service, e.g. 'Wand streichen'. "
                "If the name is unknown, the error message lists all available ones."
            ),
        ),
    ],
    menge: Annotated[
        int,
        Field(ge=1, le=10_000, description="Integer in the product's unit (m², pieces, buckets ...)."),
    ],
) -> str:
    """Creates a new order with status 'offen' (open) for an existing customer.

    The price is taken from the product table automatically. An order contains exactly one
    product or service; for several items, call the tool once per item.
    Only call it if the user explicitly wants to order or create something and customer,
    product and quantity are known. Ask for missing details, do not invent them.
    Every call creates a new order: do not repeat it after a success.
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
        int, Field(ge=1, description="Order ID, find it with bestellungen_anzeigen.")
    ],
    neuer_status: Annotated[Status, Field(description="The status the order should get.")],
) -> str:
    """Changes the status of an existing order.

    Allowed transitions: offen -> in_bearbeitung or storniert;
    in_bearbeitung -> erledigt or storniert. erledigt and storniert are final.
    Find the bestellung_id with bestellungen_anzeigen and never guess it. If several
    orders match the user's description, ask. Only cancel (storniert) on explicit
    request, because it cannot be undone.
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

        # "AND status = ?": does not match if someone else has just changed the status.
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
    # With stdio the protocol runs over standard output: do not use print() here.
    mcp.run()
