"""Load messy contact-centre exports into SQLite and report the KPIs an ops team tracks.

  python pipeline.py                      # data/ -> support.db -> KPI tables on stdout
  python pipeline.py --report kpis.md     # also write the tables to a file

Safe to re-run: loads are keyed on ticket_id / session_id, so a second run changes nothing.
"""
import argparse
import csv
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
FORMATS = ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M", "%Y-%m-%dT%H:%M:%SZ")
YES = {"y", "yes", "true", "1"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
NUMBER = re.compile(r"\+?\d[\d -]{6,}\d")   # card numbers, phone numbers, member IDs

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
  ticket_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, resolved_at TEXT, updated_at TEXT NOT NULL,
  channel TEXT NOT NULL, category TEXT, agent TEXT, csat INTEGER CHECK (csat BETWEEN 1 AND 5),
  contacts INTEGER NOT NULL, escalated INTEGER NOT NULL, handle_minutes REAL, notes TEXT);
CREATE TABLE IF NOT EXISTS bot_sessions (
  session_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, ended_at TEXT, intent TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('resolved', 'handoff', 'abandoned')), ticket_id TEXT);
CREATE TABLE IF NOT EXISTS rejects (
  source TEXT, row_number INTEGER, reason TEXT, raw TEXT, PRIMARY KEY (source, row_number));
"""


def parse_ts(text):
    """Return an ISO-8601 UTC string, None for blank, ValueError for anything else."""
    text = (text or "").strip()
    if not text:
        return None
    for f in FORMATS:
        try:
            # ponytail: exports are assumed to be in UTC; add a tz column if a source isn't
            return datetime.strptime(text, f).replace(tzinfo=timezone.utc).isoformat()
        except ValueError:
            pass
    raise ValueError("unparseable timestamp")


def redact(text):
    return NUMBER.sub("[NUMBER]", EMAIL.sub("[EMAIL]", text or ""))


def clean_ticket(row):
    """Return (clean_row, None) or (None, reason)."""
    tid = (row.get("ticket_id") or "").strip()
    if not tid:
        return None, "missing ticket_id"
    try:
        created, resolved, updated = (parse_ts(row[k]) for k in ("created_at", "resolved_at", "updated_at"))
    except ValueError as e:
        return None, str(e)
    if not created:
        return None, "missing created_at"
    if resolved and resolved < created:
        return None, "resolved before created"
    raw_csat = (row.get("csat") or "").strip()
    csat = int(raw_csat) if raw_csat.isdigit() else None
    if csat is not None and not 1 <= csat <= 5:
        return None, "csat out of range"
    minutes = None
    if resolved:
        minutes = round((datetime.fromisoformat(resolved) - datetime.fromisoformat(created)).total_seconds() / 60, 1)
    return {"ticket_id": tid, "created_at": created, "resolved_at": resolved, "updated_at": updated or created,
            "channel": row["channel"].strip().lower(), "category": row["category"].strip().lower(),
            "agent": row["agent"].strip(), "csat": csat, "contacts": int(row.get("contacts") or 1),
            "escalated": int(row["escalated"].strip().lower() in YES), "handle_minutes": minutes,
            "notes": redact(row.get("notes"))}, None


def clean_session(row):
    try:
        started, ended = parse_ts(row["started_at"]), parse_ts(row.get("ended_at"))
    except ValueError as e:
        return None, str(e)
    if row.get("outcome") not in ("resolved", "handoff", "abandoned"):
        return None, "unknown outcome"
    return {"session_id": row["session_id"], "started_at": started, "ended_at": ended,
            "intent": row["intent"], "outcome": row["outcome"], "ticket_id": row.get("ticket_id")}, None


def upsert(db, table, rows):
    if rows:
        cols = list(rows[0])
        db.executemany(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                       [tuple(r[c] for c in cols) for r in rows])


def run(data_dir=ROOT / "data", db_path=ROOT / "support.db"):
    """Extract, clean, load. Returns counts for the run summary."""
    with open(Path(data_dir) / "tickets.csv", newline="", encoding="utf-8") as f:
        raw_tickets = list(csv.DictReader(f))
    with open(Path(data_dir) / "bot_sessions.jsonl", encoding="utf-8") as f:
        raw_sessions = [json.loads(line) for line in f if line.strip()]

    latest, rejects = {}, []
    for n, row in enumerate(raw_tickets, start=2):            # row 1 is the CSV header
        clean, reason = clean_ticket(row)
        if reason:
            rejects.append(("tickets.csv", n, reason, redact(json.dumps(row))))
        elif clean["ticket_id"] not in latest or clean["updated_at"] >= latest[clean["ticket_id"]]["updated_at"]:
            latest[clean["ticket_id"]] = clean                # re-exported rows: newest version wins
    sessions = []
    for n, row in enumerate(raw_sessions, start=1):
        clean, reason = clean_session(row)
        if reason:
            rejects.append(("bot_sessions.jsonl", n, reason, json.dumps(row)))
        else:
            sessions.append(clean)

    with closing(sqlite3.connect(db_path)) as db, db:     # one transaction: every row or none
        db.executescript(SCHEMA)
        upsert(db, "tickets", list(latest.values()))
        upsert(db, "bot_sessions", sessions)
        db.executemany("INSERT OR REPLACE INTO rejects VALUES (?, ?, ?, ?)", rejects)
    return {"ticket_rows_read": len(raw_tickets), "tickets_loaded": len(latest),
            "duplicates_merged": len(raw_tickets) - len(latest) - sum(r[0] == "tickets.csv" for r in rejects),
            "sessions_loaded": len(sessions), "rejected": len(rejects)}


def queries(sql_path=ROOT / "metrics.sql"):
    """Split metrics.sql on '-- name:' markers into {name: sql}."""
    parts = re.split(r"^-- name: (\w+)\s*$", Path(sql_path).read_text(encoding="utf-8"), flags=re.M)
    return {name: sql.strip() for name, sql in zip(parts[1::2], parts[2::2])}


def table(cursor):
    head = [d[0] for d in cursor.description]
    rows = cursor.fetchall()
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def kpi_report(db_path=ROOT / "support.db"):
    with closing(sqlite3.connect(db_path)) as db:
        return "\n\n".join(f"### {name}\n\n{table(db.execute(sql))}" for name, sql in queries().items())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", default=ROOT / "data")
    p.add_argument("--db", default=ROOT / "support.db")
    p.add_argument("--report", help="write the KPI tables to this markdown file")
    args = p.parse_args(argv)
    counts = run(args.data, args.db)
    print("run:", ", ".join(f"{k} {v}" for k, v in counts.items()))
    text = kpi_report(args.db)
    print("\n" + text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
