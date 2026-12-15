English | [Deutsch](README.de.md)

# mcp-datenbank

An MCP server that lets Claude work with the customers and orders of a fictional painting company, stored in SQLite. All sample data is made up.

## Tools

| Tool | What it does |
|---|---|
| `kunde_suchen` | Search customers by name or city |
| `bestellungen_anzeigen` | List orders, optionally filtered by status |
| `bestellung_anlegen` | Create a new order for an existing customer |
| `bestellstatus_aendern` | Change the status of an order |

Order statuses: `offen` (open) → `in_bearbeitung` (in progress) → `erledigt` (done). Open and in-progress orders can also be set to `storniert` (cancelled). `erledigt` and `storniert` are final.

## Setup

Requires Python 3.10+. Commands are for PowerShell on Windows.

```powershell
git clone https://github.com/pharsydeira/mcp-datenbank.git
cd mcp-datenbank
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe datenbank.py
```

Add the server to Claude Code:

```powershell
claude mcp add malerbetrieb -- "$PWD\.venv\Scripts\python.exe" "$PWD\server.py"
```

Then ask, for example: "Which orders are still open?"

By default the server uses `malerbetrieb.db` next to `server.py`. Set the environment variable `MALER_DB` to use another file. `datenbank.py --neu` deletes the default database and rebuilds it with the sample data.

## Security

- No tool accepts SQL; all statements are fixed and parameterized.
- Inputs are validated before the database is accessed.
- Status changes are restricted to the allowed transitions.

## Tests

```powershell
.venv\Scripts\python.exe -m unittest -v
```

## License

[MIT](LICENSE)
