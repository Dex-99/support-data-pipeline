# support-data-pipeline

Turns raw contact-centre exports (tickets plus chatbot sessions) into clean SQLite tables and the KPIs a support ops team reviews every week: first-contact resolution, handle time, CSAT, escalation rate and bot containment. Bad rows go to a rejects table with a reason instead of disappearing. Customer emails and phone/card numbers are redacted before anything is stored.

No installs. Python 3.10 or newer, standard library only.

```bash
python pipeline.py --report kpis.md
python -m unittest -v
```

## Why this exists

Support teams live on these numbers, and the exports behind them are messy. The same ticket gets exported twice, timestamps come in three formats, someone types "N/A" into the CSAT column, and customers paste card numbers into chat. If the cleaning is wrong, every dashboard built on top is wrong. This repo keeps the cleaning rules in one readable place and the KPI definitions in plain SQL.

## What the run does

1. **Extract** `data/tickets.csv` (616 rows) and `data/bot_sessions.jsonl` (900 sessions).
2. **Clean** each row: parse three timestamp formats to UTC ISO-8601, normalise channel names (`"Chat "`, `"CHAT"` -> `chat`), map `Y/yes/TRUE` to 1, compute handle time, and redact emails and long numbers in free text.
3. **Validate** each row: missing ID, unparseable timestamp, resolved-before-created, CSAT outside 1-5. Failing rows land in `rejects` with the reason and a redacted copy of the raw row.
4. **Deduplicate**: when a ticket appears twice, the newest `updated_at` wins.
5. **Load** into SQLite with `INSERT OR REPLACE` on the primary key, in one transaction. Running it twice gives the same database.
6. **Report** every query in `metrics.sql` as a markdown table.

## Sample output (real run on the bundled data)

```
run: ticket_rows_read 616, tickets_loaded 596, duplicates_merged 16, sessions_loaded 900, rejected 4
```

| channel | p50 handle min | p90 handle min |
|---|---|---|
| chat | 14.0 | 22.0 |
| email | 297.0 | 507.0 |
| phone | 10.0 | 16.0 |

| journey | CSAT responses | avg CSAT |
|---|---|---|
| first contact | 233 | 4.06 |
| repeat contact | 99 | 2.95 |

| bot intent | sessions | contained % | handoff % | abandoned % |
|---|---|---|---|---|
| talk_to_agent | 179 | 2.8 | 75.4 | 21.8 |
| coverage | 188 | 34.0 | 40.4 | 25.5 |
| billing | 184 | 39.1 | 39.7 | 21.2 |
| claim_status | 192 | 60.9 | 31.8 | 7.3 |
| password_reset | 157 | 80.9 | 15.3 | 3.8 |

First-contact resolution is 69.0% across 552 resolved tickets. 44 of 369 bot handoffs point to a ticket that doesn't exist: those are customers the bot passed to "an agent" who never reached one. That is the kind of gap this query exists to catch.

All data here is synthetic (`make_data.py`, fixed seed), so the numbers show what the queries do. They are not findings about any real company.

## The SQL

`metrics.sql` holds one named query per KPI. Two worth reading:

- **Percentiles without a percentile function.** SQLite has no `PERCENTILE_CONT`, so `handle_time_minutes` ranks rows with `ROW_NUMBER()` and `COUNT()` window functions and picks the nearest rank, `ceil(p * n)`.
- **Handoffs with no ticket.** A `LEFT JOIN` from bot sessions to tickets, counting the rows where the ticket side is `NULL`.

Definitions used:

| KPI | definition |
|---|---|
| FCR | resolved tickets with exactly one contact and no escalation, divided by all resolved tickets |
| CSAT % | share of survey responses scoring 4 or 5 |
| containment | bot sessions resolved without a handoff, divided by all sessions for that intent |

## Files

```
pipeline.py       extract, clean, validate, dedupe, load, report
metrics.sql       KPI queries, one '-- name:' block each
make_data.py      writes the synthetic, deliberately messy data in data/
test_pipeline.py  timestamp parsing, redaction, rejects, idempotent reload, percentile maths
```

## Limits

- Timestamps are assumed to be UTC. A real source with local times needs a timezone column.
- Redaction is pattern-based (emails, runs of 8+ digits). It will not catch a name or an address.
- SQLite fits one analyst on one machine. The same SQL ports to Postgres or BigQuery with small changes.

## Next steps

- Schedule the run daily and alert when the rejects count jumps.
- Load into Postgres and point a Metabase or Looker Studio dashboard at it.
- Add a test per KPI against a hand-checked sample month.
