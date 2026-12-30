"""Fills a demo with a few days of enquiries, so a visitor sees a working inbox.

Only the messages (in markets/*.json) are written by hand. The facts, scores and replies come from the same code that handles live ones.
markets/samples/ keeps what that code wrote with Gemini switched on, so a new visitor doesn't use up the free quota.
Run `python samples.py` with GEMINI_API_KEY set to write them again after changing a message or a home,
or with names (`python samples.py Vikram "Dr. Brandt"`) to write only those again.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import engine
import reading
import reply

FOLDER = Path(__file__).parent / "markets" / "samples"
KEPT = {p.stem: {d["message"]: d for d in json.loads(p.read_text(encoding="utf-8"))} for p in FOLDER.glob("*.json")}


def written_in(message, made):
    """The follow-up goes out in the language of the first reply."""
    if not made["english"]:
        return "en"
    if re.search(r"[\u0900-\u097F]", message):
        return "hi"
    return "hinglish" if re.search(r"\b(hai|hain|mein|aap|kya|ka|ki)\b", made["reply"], re.I) else "es"


def by_rules(name, message, market):
    kind = reading.concern(message)
    facts = reading.read(message, market)
    if kind:
        return {
            "kind": kind,
            "facts": facts if kind in reading.TO_CRM else {},
            "score": None,
            "reply": None,
            "english": None,
            "note": reading.held_note(kind, facts),
        }
    score = reading.score(facts, market)
    return {
        "kind": None,
        "facts": facts,
        "score": score,
        "reply": reply.draft(name, facts, score["agent"], message, market),
        "english": None,
        "note": reply.reminder(message, facts, market),
    }


def fill(db, workspace, market):
    now = time.time()
    for n, (ago, name, message, ending) in reversed(list(enumerate(market["leads"]))):
        at, kept = now - ago, KEPT.get(market["code"], {}).get(message)
        made = kept or by_rules(name, message, market)
        kind, facts, score, email = made["kind"], made["facts"], made["score"], f"sample{n + 1}@example.com"
        keep, agent = kind in reading.TO_CRM, reading.agent_for(facts, market)
        lead = db.execute(
            """INSERT INTO leads(workspace,source_id,name,email,message,status,step,kind,crm,facts,extras,score,agent,follow_due,reply,sent,english,note,created,ready,closed,sample)
                             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
            (
                workspace,
                f"sample-{n}",
                name,
                email,
                message,
                ending,
                1 if kind else 3,
                kind,
                "none" if kind and not keep else "saved",
                json.dumps(facts, ensure_ascii=False),
                json.dumps({"language": written_in(message, made)}),
                json.dumps(score) if score else None,
                agent if score or keep else None,
                now + engine.FOLLOW_UP if ending == "sent" and not facts.get("purpose") and engine.FOLLOW_UP else None,
                made["reply"],
                made["reply"] if ending == "sent" else None,
                made["english"],
                made["note"],
                at,
                at + 4,
                at + 900 if ending in ("sent", "closed") else None,
            ),
        ).lastrowid
        lines = [(0, "Enquiry received and saved")]
        if score or keep:
            engine.record(
                db,
                workspace,
                lead,
                engine.crm_record({"name": name, "email": email, "message": message}, facts, score, kind, agent),
            )
        if kind:
            lines.append((2, f"{reading.KINDS[kind][0]}: held for a person, no reply written"))
        else:
            lines += [
                (2, engine.found(facts)),
                (2, engine.scored(score)),
                (4, engine.wrote(kept)),
                (4, "Saved to the CRM"),
            ]
        if ending == "sent":
            lines.append((900, "Reply approved"))
        if ending == "closed":
            lines.append((900, "Closed without a reply"))
        for wait, text in lines:
            engine.note(db, lead, text, at=at + wait)


def write(only=()):
    """Puts every sample enquiry through the real engine, with the AI on, and keeps the results."""
    os.environ["DATABASE"] = os.path.join(tempfile.mkdtemp(), "samples.db")
    engine.init()
    FOLDER.mkdir(exist_ok=True)
    for code, market in reading.MARKETS.items():
        kept = []
        for n, (_, name, message, ending) in enumerate(market["leads"]):
            if only and not any(o in name for o in only):
                kept += [KEPT[code][message]] if message in KEPT.get(code, {}) else []
                continue
            with engine.connect() as db:
                db.execute(
                    "INSERT OR IGNORE INTO workspaces(id,market,created) VALUES(?,?,?)", (code, code, time.time())
                )
                engine.accept(db, code, str(n), name, f"{n}@example.com", message)
            while engine.work():
                pass
            with engine.connect() as db:
                row = db.execute("SELECT * FROM leads ORDER BY id DESC LIMIT 1").fetchone()
            by_ai = row["kind"] or (row["reply"] or "").find("Warm regards") < 0
            print(code, name, row["status"], "" if by_ai else "(rules)", flush=True)
            if by_ai and (row["status"] == "held") == (ending == "held" or bool(row["kind"])):
                kept.append(
                    {
                        "message": message,
                        "kind": row["kind"],
                        "facts": json.loads(row["facts"]),
                        "score": json.loads(row["score"]) if row["score"] else None,
                        "reply": row["reply"],
                        "english": row["english"],
                        "note": row["note"],
                    }
                )
            elif message in KEPT.get(code, {}):
                kept.append(KEPT[code][message])  # the AI was busy, so the earlier one stays
            time.sleep(6)  # the free quota is counted per minute
        (FOLDER / f"{code}.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write(sys.argv[1:])
