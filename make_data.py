"""Write synthetic, deliberately messy contact-centre exports to data/.

Same seed, same files. Every name, number and email here is fake.
"""
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

rng = random.Random(7)
DATA = Path(__file__).parent / "data"
START = datetime(2026, 10, 1)
CHANNELS = ["chat", "Chat ", "CHAT", "email", "Email", "phone", "Phone "]
CATEGORIES = {"billing": 0.3, "claims": 0.35, "access": 0.15, "coverage": 0.2}
AGENTS = ["A. Nair", "K. Rao", "S. Pai", "M. Iyer", "R. Kamath", "D. Shetty"]
NOTES = ["Customer asked about claim status.", "Explained EOB line items.",
         "Reset link sent after verification.", "Duplicate premium charge, refund raised.",
         "Customer shared card 4111 1111 1111 1111 in chat.", "Callback requested on +91 98450 12345.",
         "Follow-up sent to member.rk@example.com.", "Explained out-of-network rules."]
FORMATS = ["%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M", "%Y-%m-%dT%H:%M:%SZ"]
MINUTES = {"chat": (4, 25), "email": (30, 600), "phone": (3, 18)}


def fmt(ts):
    return ts.strftime(rng.choice(FORMATS))


def tickets(n=600):
    rows = []
    for i in range(1, n + 1):
        channel = rng.choice(CHANNELS)
        created = START + timedelta(minutes=rng.randrange(31 * 24 * 60))
        lo, hi = MINUTES[channel.strip().lower()]
        resolved = created + timedelta(minutes=rng.uniform(lo, hi)) if rng.random() > 0.08 else None
        category = rng.choices(list(CATEGORIES), weights=CATEGORIES.values())[0]
        contacts = rng.choices([1, 2, 3], weights=[0.72, 0.2, 0.08])[0]
        escalated = rng.random() < (0.22 if contacts > 1 else 0.06)
        csat = rng.choice(["", "", "N/A"]) if rng.random() < 0.45 else str(
            rng.choices([1, 2, 3, 4, 5], weights=[6, 6, 12, 30, 46] if contacts == 1 else [20, 20, 25, 20, 15])[0])
        updated = resolved or created
        rows.append({"ticket_id": f"T{i:05d}", "created_at": fmt(created),
                     "resolved_at": fmt(resolved) if resolved else "", "updated_at": fmt(updated),
                     "channel": channel, "category": category, "agent": rng.choice(AGENTS), "csat": csat,
                     "contacts": contacts, "escalated": rng.choice(["Y", "yes", "TRUE"] if escalated else ["N", "no", "FALSE"]),
                     "notes": rng.choice(NOTES), "_updated": updated})
    # the kinds of mess real exports have
    resent = [dict(r, csat="5", notes="Survey received.", updated_at=fmt(r["_updated"] + timedelta(days=1)))
              for r in rng.sample(rows, 18) if r["resolved_at"]]          # rows re-exported after an update
    rows += resent
    for r in rows:
        del r["_updated"]
    rows[10]["ticket_id"] = ""                                        # missing key
    rows[20]["resolved_at"], rows[20]["created_at"] = "2026-10-02 09:00", "2026-10-05 09:00"  # time travel
    rows[30]["csat"] = "7"                                            # out of range
    rows[40]["created_at"] = "Oct 3rd, 9am"                           # unparseable
    rng.shuffle(rows)
    return rows


def bot_sessions(ticket_rows, n=900):
    ids = [r["ticket_id"] for r in ticket_rows if r["ticket_id"]]
    # intent: (share resolved by the bot, share handed to an agent); the rest abandon
    intents = {"claim_status": (0.62, 0.30), "billing": (0.45, 0.35), "password_reset": (0.80, 0.15),
               "coverage": (0.35, 0.40), "talk_to_agent": (0.05, 0.75)}
    out = []
    for i in range(1, n + 1):
        intent = rng.choice(list(intents))
        start = START + timedelta(minutes=rng.randrange(31 * 24 * 60))
        roll = rng.random()
        bot, agent = intents[intent]
        outcome = "resolved" if roll < bot else "handoff" if roll < bot + agent else "abandoned"
        ticket = (rng.choice(ids) if rng.random() > 0.1 else f"T9{i:04d}") if outcome == "handoff" else None
        out.append({"session_id": f"B{i:05d}", "started_at": start.isoformat() + "Z",
                    "ended_at": (start + timedelta(seconds=rng.randrange(60, 540))).isoformat() + "Z",
                    "intent": intent, "outcome": outcome, "ticket_id": ticket})
    return out


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    rows = tickets()
    with open(DATA / "tickets.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(DATA / "bot_sessions.jsonl", "w", encoding="utf-8") as f:
        for s in bot_sessions(rows):
            f.write(json.dumps(s) + "\n")
    print(f"wrote {len(rows)} ticket rows and 900 bot sessions to {DATA}")
