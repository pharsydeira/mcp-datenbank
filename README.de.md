[English](README.md) | Deutsch

# mcp-datenbank

Ein MCP-Server, über den Claude mit den Kunden und Bestellungen eines fiktiven Malerbetriebs arbeiten kann, gespeichert in SQLite. Alle Beispieldaten sind erfunden.

## Tools

| Tool | Funktion |
|---|---|
| `kunde_suchen` | Kunden nach Name oder Ort suchen |
| `bestellungen_anzeigen` | Bestellungen anzeigen, optional nach Status gefiltert |
| `bestellung_anlegen` | Neue Bestellung für einen bestehenden Kunden anlegen |
| `bestellstatus_aendern` | Status einer Bestellung ändern |

Status einer Bestellung: `offen` → `in_bearbeitung` → `erledigt`. Offene und laufende Bestellungen können auch auf `storniert` gesetzt werden. `erledigt` und `storniert` sind endgültig.

## Einrichtung

Benötigt Python 3.10+. Die Befehle gelten für PowerShell unter Windows.

```powershell
git clone https://github.com/pharsydeira/mcp-datenbank.git
cd mcp-datenbank
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe datenbank.py
```

Server in Claude Code einbinden:

```powershell
claude mcp add malerbetrieb -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

Danach zum Beispiel fragen: „Welche Bestellungen sind noch offen?“

Standardmäßig nutzt der Server `malerbetrieb.db` neben `server.py`. Über die Umgebungsvariable `MALER_DB` lässt sich eine andere Datei verwenden. `datenbank.py --neu` löscht die Standard-Datenbank und baut sie mit den Beispieldaten neu auf.

## Sicherheit

- Kein Tool nimmt SQL entgegen; alle Befehle sind fest und parametrisiert.
- Eingaben werden vor dem Datenbankzugriff geprüft.
- Statuswechsel sind auf die erlaubten Übergänge beschränkt.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest -v
```

## Lizenz

[MIT](LICENSE)
