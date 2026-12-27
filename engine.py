"""Runs each enquiry through its steps, one at a time, and never loses one.

Progress is saved after every step. If the CRM is down or the server restarts,
the enquiry waits and carries on from the step it had reached.
"""
import json
import os
import smtplib
import sqlite3
import time
import urllib.request
from contextlib import contextmanager
from email.message import EmailMessage

import llm
import reading

STEPS = ["read", "score", "save", "draft"]
WAITS = [2, 4, 8, 15, 30, 60]          # seconds between tries, then a person is asked to look
PACE = float(os.environ.get("DEMO_PACE", "0"))  # pause between steps so a viewer can follow
LEASE = 60                              # a step abandoned by a crash is picked up again after this
CRM_URL = os.environ.get("CRM_WEBHOOK_URL", "")

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY, crm_down INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, workspace TEXT, source_id TEXT, name TEXT, email TEXT, message TEXT,
  status TEXT DEFAULT 'working', step INTEGER DEFAULT 0, tries INTEGER DEFAULT 0, due REAL, problem TEXT,
  facts TEXT DEFAULT '{}', score TEXT, reply TEXT, note TEXT, copies INTEGER DEFAULT 0, created REAL, ready REAL, closed REAL,
  UNIQUE(workspace, source_id));
CREATE INDEX IF NOT EXISTS leads_due ON leads(status, due);
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, lead INTEGER, text TEXT, ok INTEGER, at REAL);
CREATE TABLE IF NOT EXISTS crm(workspace TEXT, lead INTEGER PRIMARY KEY, record TEXT);
CREATE TABLE IF NOT EXISTS hits(who TEXT, at REAL);
"""


@contextmanager
def connect():
    db = sqlite3.connect(os.environ.get("DATABASE", "firstreply.db"), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with connect() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)


def note(db, lead, text, ok=True):
    db.execute("INSERT INTO log(lead,text,ok,at) VALUES(?,?,?,?)", (lead, text, ok, time.time()))


def accept(db, workspace, source_id, name, email, message):
    """Saves the enquiry before anything else happens. The same enquiry sent twice is stored once."""
    now = time.time()
    try:
        lead = db.execute("INSERT INTO leads(workspace,source_id,name,email,message,due,created) VALUES(?,?,?,?,?,?,?)",
                          (workspace, source_id, name, email, message, now + PACE, now)).lastrowid
        note(db, lead, "Enquiry received and saved")
        return lead, True
    except sqlite3.IntegrityError:
        lead = db.execute("SELECT id FROM leads WHERE workspace=? AND source_id=?", (workspace, source_id)).fetchone()["id"]
        db.execute("UPDATE leads SET copies=copies+1 WHERE id=?", (lead,))
        note(db, lead, "The same enquiry arrived again. Ignored the copy")
        return lead, False


class CrmDown(Exception):
    pass


def save_to_crm(db, lead, record):
    if CRM_URL:
        request = urllib.request.Request(CRM_URL, json.dumps(record).encode(),
                                         {"Content-Type": "application/json", "Idempotency-Key": f"lead-{lead['id']}"})
        try:
            urllib.request.urlopen(request, timeout=10).close()
        except OSError as error:
            raise CrmDown from error
    elif db.execute("SELECT crm_down FROM workspaces WHERE id=?", (lead["workspace"],)).fetchone()["crm_down"]:
        raise CrmDown
    # Keyed by lead, so a retry after a half-finished save can't create a second record.
    db.execute("INSERT OR REPLACE INTO crm VALUES(?,?,?)", (lead["workspace"], lead["id"], json.dumps(record, ensure_ascii=False)))


def claim(db):
    """Take one enquiry that is due. The lease stops two workers taking the same one."""
    now = time.time()
    return db.execute("""UPDATE leads SET due=? WHERE id=(SELECT id FROM leads WHERE status='working' AND due<=? ORDER BY due LIMIT 1)
                         RETURNING *""", (now + LEASE, now)).fetchone()


def work():
    """Do one step of one enquiry. Returns False when there is nothing to do."""
    with connect() as db:
        lead = claim(db)
    if not lead:
        return False
    step = STEPS[lead["step"]]
    ai = llm.fill_gaps(lead["message"], reading.read(lead["message"])) if step == "read" and llm.enabled() \
        and not reading.concern(lead["message"])[0] else None  # the slow call happens outside the database lock
    try:
        with connect() as db:
            run_step(db, lead, step, ai)
    except CrmDown:
        with connect() as db:
            tries = lead["tries"] + 1
            if tries > len(WAITS):
                db.execute("UPDATE leads SET status='stuck', problem=? WHERE id=?",
                           ("The CRM didn't answer after several tries. The enquiry is safe here.", lead["id"]))
                note(db, lead["id"], "Stopped trying and asked a person to look", False)
            else:
                wait = WAITS[tries - 1]
                db.execute("UPDATE leads SET tries=?, due=?, problem=? WHERE id=?",
                           (tries, time.time() + wait, "The CRM isn't answering. The enquiry is safe and will keep trying.", lead["id"]))
                note(db, lead["id"], f"CRM didn't answer. Trying again in {wait} seconds", False)
    except Exception as error:
        with connect() as db:
            db.execute("UPDATE leads SET status='stuck', problem=? WHERE id=?",
                       ("Something unexpected happened. The enquiry is safe here.", lead["id"]))
            note(db, lead["id"], f"Unexpected problem: {type(error).__name__}", False)
        raise
    return True


def run_step(db, lead, step, ai):
    if step == "read":
        kind, why = reading.concern(lead["message"])
        if kind:
            db.execute("UPDATE leads SET status='held', note=?, step=1, ready=? WHERE id=?", (why, time.time(), lead["id"]))
            return note(db, lead["id"], "Held for a person. No reply was written")
        facts = ai if ai is not None else reading.read(lead["message"])
        db.execute("UPDATE leads SET facts=? WHERE id=?", (json.dumps(facts, ensure_ascii=False), lead["id"]))
        text = f"Read the message and found {len(facts)} fact{'' if len(facts) == 1 else 's'}"
    else:
        facts = json.loads(lead["facts"])
        score = json.loads(lead["score"]) if lead["score"] else None
        if step == "score":
            score = reading.score(facts)
            db.execute("UPDATE leads SET score=? WHERE id=?", (json.dumps(score), lead["id"]))
            text = f"Scored {score['total']} and assigned to {score['agent']}"
        elif step == "save":
            save_to_crm(db, lead, {"name": lead["name"], "email": lead["email"], "message": lead["message"], "score": score["total"],
                                   "level": score["level"], "agent": score["agent"], **{k: f["value"] for k, f in facts.items()}})
            text = "Saved to the CRM" + (f" on try {lead['tries'] + 1}" if lead["tries"] else "")
        else:
            db.execute("UPDATE leads SET reply=? WHERE id=?", (reading.draft(lead["name"], facts, score["agent"]), lead["id"]))
            text = "Wrote a reply. Waiting for approval"
    note(db, lead["id"], text)
    after = lead["step"] + 1
    now = time.time()
    db.execute("UPDATE leads SET step=?, tries=0, problem=NULL, due=?, status=?, ready=? WHERE id=?",
               (after, now + PACE, "waiting" if after == len(STEPS) else "working", now if after == len(STEPS) else None, lead["id"]))


def send(to, subject, body):
    """Uses SMTP when configured. Otherwise nothing leaves the app, which is what a public demo needs."""
    host = os.environ.get("SMTP_HOST")
    if not host:
        return "demo"
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = os.environ["SMTP_FROM"], to, subject
    message.set_content(body)
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", 587)), timeout=20) as server:
        if os.environ.get("SMTP_USER"):
            server.starttls()
            server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(message)
    return "sent"


def loop():
    while True:
        try:
            if not work():
                time.sleep(0.25)
        except Exception:
            time.sleep(1)
