# Handoff Ledger

A small, offline, dependency-free Python utility for tracking task handoffs across independent automation systems. It addresses a common reliability problem: a request to one transport times out and a fallback accidentally executes the same task twice.

The ledger stores task IDs, transport labels, state transitions, and timestamps in SQLite. It makes local reservations atomic and gives automation authors a way to distinguish a confirmed unsent operation from an uncertain one. It does not execute tasks, connect to AI providers, or scrape any service.

This is an early release inspired by The Lab, a learning project exploring interoperable, local-first workflows for independent creators and student developers. It is not yet a production-proven system. The initial implementation and tests were prepared with AI assistance.

## Quickstart

Requires Python 3.10+; no third-party packages.

```sh
python3 handoff_ledger.py --db example.db reserve demo-01 direct
python3 handoff_ledger.py --db example.db transition demo-01 reserved sending
python3 handoff_ledger.py --db example.db transition demo-01 sending complete
python3 handoff_ledger.py --db example.db history demo-01
```

A duplicate reservation exits with status 3. Invalid transitions and database errors exit with status 2.

### Safe fallback

If a destination definitely did not receive a task, explicitly record that evidence:

```sh
python3 handoff_ledger.py --db example.db reserve demo-02 direct
python3 handoff_ledger.py --db example.db transition demo-02 reserved not_sent --confirmed-not-sent
python3 handoff_ledger.py --db example.db transition demo-02 not_sent reserved --route backup
```

If submission may have succeeded, move from `sending` to `uncertain`. Do **not** re-reserve the ID until actual evidence establishes non-delivery. Reconcile a confirmed completion instead when possible.

### Integration contract

- Use one stable, opaque task ID across all transports.
- Reserve before attempting an operation; act only when the reservation succeeds.
- Transition from `reserved` to `sending` before initiating submission.
- Each transition compares against the existing state in a SQLite transaction. If that fails, stop rather than proceeding.
- Record `complete` only after confirmation. A timeout is not proof of non-delivery.
- This tool only coordinates clients that share the **same local database**. It cannot provide exactly-once delivery across distributed or external services. Use server-side idempotency keys where supported and reconcile any crashed/in-flight operation manually.

### Use as a library

```python
from handoff_ledger import Ledger

ledger = Ledger("example.db")
if ledger.reserve("opaque-task-id", "primary"):
    ledger.transition("opaque-task-id", "reserved", "sending")
    # Submit to your own destination here.
    # Record the outcome only after observing it.
```

## Privacy and safety

This project does not store prompts, responses, credentials, or private endpoints. Use opaque IDs and non-sensitive transport labels; the database is not encrypted. Keep it on a private local filesystem. No network calls or telemetry are included. Do not put the database on a shared network filesystem; SQLite locking guarantees depend on the filesystem. No claim of tamper-proof auditing is made.

## Tests

```sh
python3 -m unittest -v
```

## Contributing

Feedback, reproducible bug reports, documentation improvements, and tests are welcome. Near-term ideas include export/import interoperability and explicit reconciliation workflows. Please use synthetic examples, not actual credentials, prompts, or sensitive records.

Licensed under the MIT License. See LICENSE.
