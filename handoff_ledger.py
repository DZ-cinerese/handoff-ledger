"""A local, transport-neutral task handoff ledger."""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.1.0"
STATES = ("reserved", "sending", "uncertain", "complete", "not_sent")
TRANSITIONS = {
    "reserved": {"sending", "not_sent"},
    "sending": {"complete", "uncertain", "not_sent"},
    "uncertain": {"complete", "not_sent"},
    "not_sent": {"reserved"},
    "complete": set(),
}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class LedgerError(Exception):
    pass


def validate_label(value):
    if not value or len(value) > 128 or any(ord(c) < 32 for c in value):
        raise LedgerError("Identifiers must contain 1–128 printable characters")
    return value


class Ledger:
    def __init__(self, path):
        self.path = Path(path).expanduser()

    def connect(self):
        # Do not store prompt, reply, token, or credential data.
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                route TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN
                    ('reserved','sending','uncertain','complete','not_sent')),
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                sequence INTEGER PRIMARY KEY,
                task_id TEXT NOT NULL REFERENCES tasks(id),
                previous_state TEXT,
                state TEXT NOT NULL,
                route TEXT NOT NULL,
                occurred_at TEXT NOT NULL
            );
        """)
        return db

    def reserve(self, task_id, route):
        """Claim a new ID exactly once locally; false means it already exists."""
        validate_label(task_id)
        validate_label(route)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = utc_now()
            cur = db.execute(
                "INSERT OR IGNORE INTO tasks VALUES (?,?,'reserved',?)",
                (task_id, route, now),
            )
            if cur.rowcount != 1:
                return False
            db.execute(
                "INSERT INTO events(task_id,previous_state,state,route,occurred_at)"
                " VALUES (?,NULL,'reserved',?,?)", (task_id, route, now)
            )
            return True

    def transition(self, task_id, expected, target, route=None):
        """Compare-and-swap. Retry only after affirmative evidence of non-delivery."""
        if target not in TRANSITIONS.get(expected, set()):
            raise LedgerError(f"Invalid transition: {expected} -> {target}")
        if route is not None and not (expected == "not_sent" and target == "reserved"):
            raise LedgerError("Change routes only when re-reserving a confirmed unsent task")
        if route is not None:
            validate_label(route)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise LedgerError("Unknown task")
            if row["state"] != expected:
                raise LedgerError(f"Expected {expected}, actual state {row['state']}")
            next_route = route if route is not None else row["route"]
            now = utc_now()
            db.execute("UPDATE tasks SET state=?,route=?,updated_at=? WHERE id=?",
                       (target, next_route, now, task_id))
            db.execute(
                "INSERT INTO events(task_id,previous_state,state,route,occurred_at)"
                " VALUES (?,?,?,?,?)", (task_id, expected, target, next_route, now)
            )

    def get(self, task_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise LedgerError("Unknown task")
            return dict(row)

    def history(self, task_id=None):
        with closing(self.connect()) as db:
            if task_id is None:
                rows = db.execute("SELECT * FROM events ORDER BY sequence")
            else:
                rows = db.execute("SELECT * FROM events WHERE task_id=? ORDER BY sequence",
                                  (task_id,))
            return [dict(row) for row in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Path to local SQLite file")
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    reserve = commands.add_parser("reserve", help="Claim a new task ID")
    reserve.add_argument("id")
    reserve.add_argument("route")
    move = commands.add_parser("transition", help="Record an observed state change")
    move.add_argument("id")
    move.add_argument("expected", choices=STATES)
    move.add_argument("target", choices=STATES)
    move.add_argument("--route")
    move.add_argument("--confirmed-not-sent", action="store_true",
                      help="Affirm evidence the operation did not reach the destination")
    get = commands.add_parser("get")
    get.add_argument("id")
    history = commands.add_parser("history", help="Export metadata as JSON Lines")
    history.add_argument("id", nargs="?")
    args = parser.parse_args(argv)
    try:
        ledger = Ledger(args.db)
        if args.command == "reserve":
            claimed = ledger.reserve(args.id, args.route)
            print(json.dumps({"claimed": claimed, "task": ledger.get(args.id)}))
            return 0 if claimed else 3
        if args.command == "transition":
            if args.target == "not_sent" and not args.confirmed_not_sent:
                raise LedgerError("Use --confirmed-not-sent only with affirmative evidence")
            ledger.transition(args.id, args.expected, args.target, args.route)
            print(json.dumps(ledger.get(args.id)))
        elif args.command == "get":
            print(json.dumps(ledger.get(args.id)))
        else:
            for event in ledger.history(args.id):
                print(json.dumps(event))
        return 0
    except (LedgerError, sqlite3.Error, OSError) as exc:
        print(f"handoff-ledger: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
