-- KPI queries. pipeline.py runs each block in order; '-- name:' starts a block.

-- name: volume_by_channel
SELECT channel,
       COUNT(*)                                   AS tickets,
       ROUND(100.0 * AVG(resolved_at IS NOT NULL), 1) AS resolved_pct,
       ROUND(100.0 * AVG(escalated), 1)           AS escalated_pct
FROM tickets
GROUP BY channel
ORDER BY tickets DESC;

-- name: handle_time_minutes
-- Median and 90th percentile by nearest rank: rank = ceil(p * n).
WITH ranked AS (
  SELECT channel, handle_minutes,
         ROW_NUMBER() OVER (PARTITION BY channel ORDER BY handle_minutes) AS rn,
         COUNT(*)     OVER (PARTITION BY channel)                         AS n
  FROM tickets
  WHERE handle_minutes IS NOT NULL
)
SELECT channel,
       MAX(CASE WHEN rn = (n + 1) / 2     THEN handle_minutes END) AS p50,
       MAX(CASE WHEN rn = (9 * n + 9) / 10 THEN handle_minutes END) AS p90
FROM ranked
GROUP BY channel
ORDER BY channel;

-- name: first_contact_resolution
-- Resolved on the first contact and never escalated.
SELECT COUNT(*)                                                    AS resolved_tickets,
       ROUND(100.0 * AVG(contacts = 1 AND escalated = 0), 1)       AS fcr_pct
FROM tickets
WHERE resolved_at IS NOT NULL;

-- name: csat_by_category
SELECT category,
       COUNT(csat)                                AS responses,
       ROUND(AVG(csat), 2)                        AS avg_csat,
       ROUND(100.0 * AVG(csat >= 4), 1)           AS csat_pct
FROM tickets
WHERE csat IS NOT NULL
GROUP BY category
ORDER BY avg_csat;

-- name: csat_first_contact_vs_repeat
SELECT CASE WHEN contacts = 1 THEN 'first contact' ELSE 'repeat contact' END AS journey,
       COUNT(csat)                                AS responses,
       ROUND(AVG(csat), 2)                        AS avg_csat
FROM tickets
WHERE csat IS NOT NULL
GROUP BY journey;

-- name: bot_containment_by_intent
SELECT intent,
       COUNT(*)                                   AS sessions,
       ROUND(100.0 * AVG(outcome = 'resolved'), 1)  AS contained_pct,
       ROUND(100.0 * AVG(outcome = 'handoff'), 1)   AS handoff_pct,
       ROUND(100.0 * AVG(outcome = 'abandoned'), 1) AS abandoned_pct
FROM bot_sessions
GROUP BY intent
ORDER BY contained_pct;

-- name: handoffs_with_no_ticket
-- Bot said "passing you to an agent" but no ticket exists: customers who fell through the gap.
SELECT COUNT(*) AS handoffs, SUM(t.ticket_id IS NULL) AS no_ticket_found
FROM bot_sessions b
LEFT JOIN tickets t ON t.ticket_id = b.ticket_id
WHERE b.outcome = 'handoff';

-- name: rejected_rows
SELECT source, reason, COUNT(*) AS rows
FROM rejects
GROUP BY source, reason
ORDER BY rows DESC;
