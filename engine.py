"""Runs each enquiry through its steps, one at a time, and never loses one.

Progress is saved after every step, so a restart carries on from the step it had reached.
Saving to the CRM is a separate job: if the CRM is down the reply is still ready, and the save waits its turn.
"""

import json
import logging
import os
import smtplib
import sqlite3
import time
from contextlib import contextmanager
from email.message import EmailMessage

import alerts
import crm
import llm
import mind
import pen
import reading
import reply

log = logging.getLogger("first-reply")
STEPS = ["read", "score", "draft"]
WAITS = [2, 4, 8, 15, 30, 60, 300, 900, 3600]  # seconds between tries at the CRM, then a person is asked to look
PACE = float(os.environ.get("DEMO_PACE", "0"))  # pause between steps so a viewer can follow
AI_WAITS = [4, 12]  # when the AI is busy, before the rules write it instead
FOLLOW_UP = (
    float(os.environ.get("FOLLOW_UP_DAYS", "2")) * 86400
)  # one short second message if nobody answers. 0 turns it off
LEASE = 240  # a job abandoned by a crash is picked up again after this

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY, market TEXT DEFAULT 'in', crm_down INTEGER DEFAULT 0, visitor TEXT DEFAULT '', served REAL DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS leads(id INTEGER PRIMARY KEY, workspace TEXT, source_id TEXT, name TEXT, email TEXT, message TEXT,
  status TEXT DEFAULT 'working', step INTEGER DEFAULT 0, due REAL, problem TEXT, kind TEXT,
  crm TEXT DEFAULT 'none', crm_tries INTEGER DEFAULT 0, crm_due REAL, crm_problem TEXT,
  facts TEXT DEFAULT '{}', extras TEXT DEFAULT '{}', score TEXT, agent TEXT, ai_tries INTEGER DEFAULT 0, sent TEXT, follow_due REAL, follow INTEGER DEFAULT 0, reply TEXT, english TEXT, note TEXT, copies INTEGER DEFAULT 0, sample INTEGER DEFAULT 0, created REAL, ready REAL, closed REAL,
  UNIQUE(workspace, source_id));
CREATE INDEX IF NOT EXISTS leads_due ON leads(status, due);
CREATE INDEX IF NOT EXISTS leads_crm ON leads(crm, crm_due);
CREATE INDEX IF NOT EXISTS leads_workspace ON leads(workspace, id);
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, lead INTEGER, text TEXT, ok INTEGER, at REAL);
CREATE INDEX IF NOT EXISTS log_lead ON log(lead, id);
CREATE TABLE IF NOT EXISTS crm(workspace TEXT, lead INTEGER PRIMARY KEY, record TEXT);
CREATE INDEX IF NOT EXISTS crm_workspace ON crm(workspace);
CREATE TABLE IF NOT EXISTS hits(who TEXT, at REAL);
CREATE INDEX IF NOT EXISTS hits_who ON hits(who, at);
CREATE INDEX IF NOT EXISTS hits_at ON hits(at);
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
        db.execute("DROP INDEX IF EXISTS leads_follow")
        have = {row["name"] for row in db.execute("PRAGMA table_info(leads)")}
        for column in (
            "extras TEXT DEFAULT '{}'",
            "english TEXT",
            "agent TEXT",
            "ai_tries INTEGER DEFAULT 0",
            "sent TEXT",
            "follow_due REAL",
            "follow INTEGER DEFAULT 0",
        ):  # a database made by an earlier version
            if column.split()[0] not in have:
                db.execute(f"ALTER TABLE leads ADD COLUMN {column}")
        db.execute("CREATE INDEX leads_follow ON leads(status, follow_due)")


def note(db, lead, text, ok=True, at=None):
    db.execute("INSERT INTO log(lead,text,ok,at) VALUES(?,?,?,?)", (lead, text, ok, at or time.time()))


def found(facts):
    return f"Read the message and found {len(facts)} fact{'' if len(facts) == 1 else 's'}"


def wrote(ai, what="a reply"):
    return f"Wrote {what}{' with AI and checked it against the listing' if ai else ''}. Waiting for approval"


def scored(score):
    return f"Scored {score['total']} and assigned to {score['agent']}"


def lead_sent(lead):
    return (lead["sent"] or "") if "sent" in lead.keys() else ""


def crm_record(lead, facts, score, kind=None, agent=None):
    """score is None for people who were held, such as someone with a home to sell."""
    return {
        "name": lead["name"],
        "email": lead["email"],
        "message": lead["message"],
        "type": reading.KINDS[kind][0] if kind else "Buyer",
        "score": score["total"] if score else None,
        "level": score["level"] if score else "held",
        "agent": agent or (score or {}).get("agent", ""),
        "status": "Do not contact" if kind == "stop" else "Reply sent" if lead_sent(lead) else "Open",
        "reply": lead_sent(lead),
        "summary": [f["label"] for k, f in facts.items() if k not in ("before", "phone")],
        **{k: f.get("when") or f["value"] for k, f in facts.items() if k not in ("before", "avoid")},
    }


def market_of(db, workspace):
    row = db.execute("SELECT market FROM workspaces WHERE id=?", (workspace,)).fetchone()
    return reading.MARKETS[row["market"] if row else "in"]


def record(db, workspace, lead, data):
    # Keyed by lead, so a retry after a half-finished save can't create a second record.
    db.execute("INSERT OR REPLACE INTO crm VALUES(?,?,?)", (workspace, lead, json.dumps(data, ensure_ascii=False)))


def accept(db, workspace, source_id, name, email, message):
    """Saves the enquiry before anything else happens. The same enquiry sent twice is stored once."""
    now = time.time()
    try:
        lead = db.execute(
            "INSERT INTO leads(workspace,source_id,name,email,message,due,created) VALUES(?,?,?,?,?,?,?)",
            (workspace, source_id, name, email, message, now + PACE, now),
        ).lastrowid
        note(db, lead, "Enquiry received and saved")
        return lead, True
    except sqlite3.IntegrityError:
        lead = db.execute("SELECT id FROM leads WHERE workspace=? AND source_id=?", (workspace, source_id)).fetchone()[
            "id"
        ]
        db.execute("UPDATE leads SET copies=copies+1 WHERE id=?", (lead,))
        note(db, lead, "The same enquiry arrived again. Ignored the copy")
        return lead, False


def claim(db):
    """Take one enquiry that is due. The lease stops two workers taking the same one."""
    now = time.time()
    if not db.execute("SELECT 1 FROM leads WHERE status='working' AND due<=? LIMIT 1", (now,)).fetchone():
        return None
    # Whoever was served longest ago goes first, so one busy demo can't keep everybody else waiting.
    lead = db.execute(
        """UPDATE leads SET due=? WHERE id=(SELECT l.id FROM leads l JOIN workspaces w ON w.id=l.workspace
                         WHERE l.status='working' AND l.due<=? ORDER BY w.served, l.due LIMIT 1) RETURNING *""",
        (now + LEASE, now),
    ).fetchone()
    if lead:  # another worker may have taken it first
        db.execute("UPDATE workspaces SET served=? WHERE id=?", (now, lead["workspace"]))
    return lead


def claim_save(db):
    now = time.time()
    if not db.execute("SELECT 1 FROM leads WHERE crm='waiting' AND crm_due<=? LIMIT 1", (now,)).fetchone():
        return None
    return db.execute(
        """UPDATE leads SET crm_due=? WHERE id=(SELECT id FROM leads WHERE crm='waiting' AND crm_due<=? ORDER BY crm_due LIMIT 1)
                         RETURNING *""",
        (now + LEASE, now),
    ).fetchone()


def claim_follow_up(db):
    """A reply that went out days ago and got no answer. Somebody who wrote again has answered."""
    now = time.time()
    if not db.execute("SELECT 1 FROM leads WHERE status='sent' AND follow_due<=? LIMIT 1", (now,)).fetchone():
        return None
    lead = db.execute(
        "UPDATE leads SET follow_due=? WHERE id=(SELECT id FROM leads WHERE status='sent' AND follow_due<=? ORDER BY follow_due LIMIT 1) RETURNING *",
        (now + LEASE, now),
    ).fetchone()
    if (
        lead
        and db.execute(
            "SELECT 1 FROM leads WHERE workspace=? AND lower(email)=lower(?) AND id>?",
            (lead["workspace"], lead["email"], lead["id"]),
        ).fetchone()
    ):
        db.execute("UPDATE leads SET follow_due=NULL WHERE id=?", (lead["id"],))
        note(db, lead["id"], "They wrote again, so no follow-up is needed")
        return None
    return lead


def ask_ai(lead, step, market, who):
    if not llm.enabled() or reading.concern(lead["message"]) in ("trick", "stop"):
        return None
    try:
        if step == "read":
            return mind.read(lead["message"], market, who)
        if step == "draft":
            facts = json.loads(lead["facts"])
            return pen.write(
                lead["name"],
                lead["message"],
                facts,
                json.loads(lead["extras"]),
                reading.matches(facts, market),
                lead["agent"],
                market,
                who,
                sent=lead["sent"] or "",
            )
    except Exception:  # whatever the AI sent back, the rules can still do the job
        log.exception("The AI's answer for enquiry %s couldn't be used", lead["id"])
    return None


def work():
    """Do one job. Replies come before CRM saves, and follow-ups last. Returns False when there is nothing to do."""
    with connect() as db:
        lead = claim(db)
        save = None if lead else claim_save(db)
        again = None if lead or save else claim_follow_up(db)
        job = lead or save or again
        place = (
            db.execute("SELECT market, visitor FROM workspaces WHERE id=?", (job["workspace"],)).fetchone()
            if job
            else None
        )
    if not job:
        return False
    market, who = reading.MARKETS[place["market"]], place["visitor"] or job["email"].lower()
    if save:
        save_one(save)
        return True
    try:
        step = STEPS[lead["step"]] if lead else "draft"
        ai = ask_ai(job, step, market, who)  # slow, so it happens before the database is locked
        busy = (
            ai is None
            and step != "score"
            and llm.enabled()
            and not llm.last.startswith(("paused", "working"))
            and reading.concern(job["message"]) not in ("trick", "stop")
        )
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            # While the AI was writing, somebody may have closed this one, or the person may have asked us to stop.
            now = db.execute("SELECT status, step, due, follow_due FROM leads WHERE id=?", (job["id"],)).fetchone()
            if (now["status"], now["step"], now["due"] if lead else now["follow_due"]) != (
                job["status"],
                job["step"],
                job["due"] if lead else job["follow_due"],
            ):
                return True
            if busy and job["ai_tries"] < len(AI_WAITS):
                wait = AI_WAITS[job["ai_tries"]]
                db.execute(
                    f"UPDATE leads SET ai_tries=ai_tries+1, {'due' if lead else 'follow_due'}=? WHERE id=?",
                    (time.time() + wait, job["id"]),
                )
                note(db, job["id"], f"The AI is busy. Trying again in {wait} seconds", False)
            elif lead:
                run_step(db, lead, step, market, ai)
            else:
                follow_up(db, again, market, ai)
    except Exception as error:  # one bad enquiry must never hold up the rest
        with connect() as db:
            if lead:
                db.execute(
                    "UPDATE leads SET status='stuck', problem=? WHERE id=?",
                    ("Something unexpected happened. The enquiry is safe here.", job["id"]),
                )
            else:
                db.execute("UPDATE leads SET follow_due=NULL WHERE id=?", (job["id"],))
            note(db, job["id"], f"Unexpected problem: {type(error).__name__}", False)
        log.exception("Enquiry %s could not be processed", job["id"])
    return True


def follow_up(db, lead, market, ai):
    """The second message goes through the same approval as the first."""
    if db.execute(
        "SELECT 1 FROM leads WHERE workspace=? AND lower(email)=lower(?) AND id>? LIMIT 1",
        (lead["workspace"], lead["email"], lead["id"]),
    ).fetchone():
        return db.execute(
            "UPDATE leads SET follow_due=NULL WHERE id=?", (lead["id"],)
        )  # they wrote again while this was being written
    ai, facts = ai if ai and ai.get("reply") else None, json.loads(lead["facts"])
    words = ai["reply"] if ai else reply.follow_up(lead["name"], facts, lead["agent"], market)
    if db.execute(
        "UPDATE leads SET status='waiting', reply=?, english=?, note=?, follow=follow+1, follow_due=NULL, ai_tries=0, closed=NULL, ready=? WHERE id=? AND status='sent'",
        (
            words,
            ai and ai["english"],
            "No new enquiry from them since your reply. If they answered by email, it is in your inbox and not here, so look there first. This is a short follow-up, and the only one.",
            time.time(),
            lead["id"],
        ),
    ).rowcount:
        note(db, lead["id"], wrote(ai, "a follow-up"))


def why_rules(ai):
    """Says why the AI didn't write this one, so nobody takes a plain reply for the AI's best."""
    if not llm.enabled():
        return ""
    return (
        "The AI's drafts had things that aren't in the listing, so the plain rules wrote this one."
        if ai
        else "The AI is busy, so the plain rules wrote this one. You can ask for a new draft in a minute."
    )


def run_step(db, lead, step, market, ai):
    now, message = time.time(), lead["message"]
    if step == "read":
        if ai:
            facts, kind, extras = ai
        else:
            facts, kind, extras = reading.read(message, market), reading.concern(message), {}
            kind = kind or ("unsure" if reading.unclear(message, facts) else None)
        known = kind == "stop" and silence(db, lead)
        for old in db.execute(
            "UPDATE leads SET status='sent', note='They wrote again, so the follow-up was dropped. Answer their new message.', closed=? WHERE workspace=? AND lower(email)=lower(?) AND id<? AND status='waiting' AND follow>0 RETURNING id",
            (now, lead["workspace"], lead["email"], lead["id"]),
        ).fetchall():
            note(db, old["id"], "They wrote again, so the follow-up wasn't needed")
        if kind:
            keep = (
                kind in reading.TO_CRM
            )  # a seller, another agent or an unhappy client is still somebody to look after
            facts = facts if keep else {}
            agent = reading.agent_for(facts, market)
            db.execute(
                "UPDATE leads SET status='held', kind=?, note=?, step=1, ready=?, facts=?, agent=?, crm=?, crm_due=? WHERE id=?",
                (
                    kind,
                    reading.held_note(kind, facts),
                    now,
                    json.dumps(facts, ensure_ascii=False),
                    agent if keep else None,
                    "waiting" if keep or known else "none",
                    now,
                    lead["id"],
                ),
            )
            if kind == "complaint":
                alerts.send(f"Unhappy customer: {lead['name']} ({lead['email']}). Call them today.")
            return note(db, lead["id"], f"{reading.KINDS[kind][0]}: held for a person, no reply written")
        facts = remembered(db, lead, facts)
        db.execute(
            "UPDATE leads SET facts=?, extras=? WHERE id=?",
            (json.dumps(facts, ensure_ascii=False), json.dumps(extras, ensure_ascii=False), lead["id"]),
        )
        text = found(facts)
    else:
        facts = json.loads(lead["facts"])
        if step == "score":
            score = reading.score(facts, market)
            db.execute(
                "UPDATE leads SET score=?, agent=?, crm='waiting', crm_due=? WHERE id=?",
                (json.dumps(score), score["agent"], now, lead["id"]),
            )
            if score["level"] == "hot":
                alerts.send(
                    f"Hot enquiry, {score['total']} points: {lead['name']} for {score['agent']}. {', '.join(f['label'] for f in facts.values())}"
                )
            text = scored(score)
        else:
            written = ai if ai and ai.get("reply") else None
            words = written["reply"] if written else reply.draft(lead["name"], facts, lead["agent"], message, market)
            note_ = (
                reply.checks(message, facts, market, json.loads(lead["extras"]), written)
                if written
                else reply.reminder(message, facts, market, why_rules(ai))
            )
            db.execute(
                "UPDATE leads SET reply=?, english=?, note=? WHERE id=?",
                (words, written and written["english"], note_, lead["id"]),
            )
            text = wrote(written)
    note(db, lead["id"], text)
    after = lead["step"] + 1
    done = after == len(STEPS)
    db.execute(
        "UPDATE leads SET step=?, ai_tries=0, problem=NULL, due=?, status=?, ready=? WHERE id=?",
        (after, now + PACE, "waiting" if done else "working", now if done else None, lead["id"]),
    )


def silence(db, lead):
    """They asked us to stop: nothing that was still waiting for them goes out any more."""
    others = db.execute(
        "SELECT id FROM leads WHERE workspace=? AND lower(email)=lower(?) AND id<? AND (status IN ('waiting','working','stuck') OR follow_due IS NOT NULL)",
        (lead["workspace"], lead["email"], lead["id"]),
    ).fetchall()
    for other in others:
        db.execute(
            "UPDATE leads SET follow_due=NULL, closed=coalesce(closed, ?), status=CASE WHEN status='sent' THEN 'sent' ELSE 'closed' END WHERE id=?",
            (time.time(), other["id"]),
        )
        note(db, other["id"], "They asked for no more contact, so this was closed")
    known = db.execute(
        "SELECT crm.lead, crm.record FROM crm JOIN leads ON leads.id=crm.lead WHERE leads.workspace=? AND lower(leads.email)=lower(?) AND leads.id<?",
        (lead["workspace"], lead["email"], lead["id"]),
    ).fetchall()
    for row in known:
        record(db, lead["workspace"], row["lead"], {**json.loads(row["record"]), "status": "Do not contact"})
    return bool(known)


def remembered(db, lead, facts):
    """Somebody writing again expects us to know what they told us last time."""
    row = db.execute(
        """SELECT facts FROM leads WHERE workspace=? AND lower(email)=lower(?) AND id<? AND facts!='{}' ORDER BY id DESC LIMIT 1""",
        (lead["workspace"], lead["email"], lead["id"]),
    ).fetchone()
    old = (
        {
            k: f
            for k, f in json.loads(row["facts"]).items()
            if k in ("budget", "bhk", "area", "avoid", "loan", "phone") and k not in facts
        }
        if row
        else {}
    )
    if not old or facts.get("purpose") or "home" in facts and "visit" not in facts:
        return facts
    return {**facts, **old, "before": reading.fact(True, "", ", ".join(f["label"] for f in old.values()))}


def save_one(lead):
    """Put one enquiry in the CRM, or arrange to try again."""
    data = crm_record(
        lead,
        json.loads(lead["facts"]),
        json.loads(lead["score"]) if lead["score"] else None,
        lead["kind"],
        lead["agent"],
    )
    try:
        with connect() as db:
            known = db.execute("SELECT 1 FROM crm WHERE lead=?", (lead["id"],)).fetchone()
        if crm.connected():
            crm.push(lead["id"], data, news=bool(known and data["reply"]))
        with connect() as db:
            if (
                not crm.connected()
                and db.execute("SELECT crm_down FROM workspaces WHERE id=?", (lead["workspace"],)).fetchone()[
                    "crm_down"
                ]
            ):
                raise crm.Down("CRM didn't answer")
            record(db, lead["workspace"], lead["id"], data)
            db.execute(
                "UPDATE leads SET crm=CASE WHEN sent IS ? THEN 'saved' ELSE 'waiting' END, crm_problem=NULL, crm_tries=0 WHERE id=?",
                (lead["sent"], lead["id"]),
            )  # a reply may have gone out meanwhile
            note(
                db,
                lead["id"],
                f"{'Reply added' if known and data['reply'] else 'Marked “Do not contact”' if lead['kind'] == 'stop' else 'Saved'} {'in' if lead['kind'] == 'stop' else 'to'} {'HubSpot' if crm.HUBSPOT_TOKEN else 'the CRM'}"
                + (f" on try {lead['crm_tries'] + 1}" if lead["crm_tries"] else ""),
            )
    except crm.Down as problem:
        tries = lead["crm_tries"] + 1
        with connect() as db:
            if tries > len(WAITS):
                db.execute(
                    "UPDATE leads SET crm='stuck', crm_tries=?, crm_problem=? WHERE id=?",
                    (tries, f"{problem}. It has stopped trying. The enquiry is safe here.", lead["id"]),
                )
                note(db, lead["id"], f"{problem}. Stopped trying and asked a person to look", False)
            else:
                wait = WAITS[tries - 1]
                db.execute(
                    "UPDATE leads SET crm_tries=?, crm_due=?, crm_problem=? WHERE id=?",
                    (
                        tries,
                        time.time() + wait,
                        f"{problem}. Your reply isn't held up, and it will keep trying to save.",
                        lead["id"],
                    ),
                )
                note(
                    db,
                    lead["id"],
                    f"{problem}. Trying again in {wait if wait < 60 else wait // 60} {'seconds' if wait < 60 else 'minutes' if wait > 60 else 'minute'}",
                    False,
                )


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
        except Exception:  # the database itself is in trouble: wait and carry on
            log.exception("Worker problem")
            time.sleep(1)
