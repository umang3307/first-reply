"""First Reply: every enquiry read, scored, saved and answered, with a person approving each reply."""

import csv
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import unquote

from flask import Flask, Response, abort, jsonify, render_template, request

import crm
import engine
import llm
import reading
import samples
import truth

app = Flask(__name__)
if os.environ.get("BEHIND_PROXY"):  # hosts like Render pass the visitor's address in a header
    from werkzeug.middleware.proxy_fix import ProxyFix

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024
app.json.ensure_ascii = False
engine.init()

OWNER_PASSWORD = os.environ.get("OWNER_PASSWORD", "")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")
LIVE = bool(OWNER_PASSWORD)
MARKET = os.environ.get("MARKET", "in")
if MARKET not in reading.MARKETS:
    raise SystemExit(f"MARKET must be one of: {', '.join(reading.MARKETS)}")
SAMPLES = os.environ.get("SAMPLE_DATA", "1") == "1"
if (os.environ.get("SMTP_HOST") or crm.connected()) and not LIVE:
    raise SystemExit("Set OWNER_PASSWORD before connecting real email or a real CRM.")
if LIVE:
    with engine.connect() as _db:
        _db.execute("INSERT OR REPLACE INTO workspaces(id,market,created) VALUES('live',?,?)", (MARKET, time.time()))
EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


@app.after_request
def headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(RecursionError)
@app.errorhandler(OverflowError)
@app.errorhandler(UnicodeEncodeError)
def unreadable(_error):
    return jsonify(error="That request can't be read."), 400


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(502)
def problem(error):
    return jsonify(error=error.description), error.code


def visitor():
    """The visitor's address. Render sits behind Cloudflare, which sets this header itself and overwrites anything a visitor sends."""
    address = (os.environ.get("BEHIND_PROXY") and request.headers.get("CF-Connecting-IP") or request.remote_addr or "")[
        :60
    ]
    try:  # one home or phone gets a whole block of IPv6 addresses, so count the block
        ip = ipaddress.ip_address(address)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else address
    except ValueError:
        return address


def recent(db, who, seconds):
    return db.execute("SELECT count(*) FROM hits WHERE who=? AND at>?", (who, time.time() - seconds)).fetchone()[0]


def allow(db, who, limit, seconds):
    now = time.time()
    db.execute("DELETE FROM hits WHERE at<?", (now - 3600,))
    if recent(db, who, seconds) >= limit:
        return False
    db.execute("INSERT INTO hits VALUES(?,?)", (who, now))
    return True


def workspace(db):
    if LIVE:
        guesses = f"login:{visitor()}"
        if recent(db, guesses, 300) >= 10:
            abort(429, "Too many attempts. Wait five minutes.")
        if not secrets.compare_digest(unquote(request.headers.get("X-Session", "")).encode(), OWNER_PASSWORD.encode()):
            allow(db, guesses, 10, 300)
            db.commit()
            abort(401, "Wrong password.")
        return "live"
    row = db.execute("SELECT id FROM workspaces WHERE id=?", (request.headers.get("X-Session", ""),)).fetchone()
    return row["id"] if row else abort(401, "This demo has expired. Reload the page to start again.")


def clean(data):
    if not isinstance(data, dict):
        abort(400, "Send a JSON object.")
    out = {}
    for key, limit in (("name", 80), ("email", 200), ("message", 2000)):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            abort(400, f"Please fill in the {key}.")
        if len(value) > limit:
            abort(400, f"The {key} is too long.")
        value.encode()  # half of an emoji can't be stored or emailed
        out[key] = value.strip()
    out["name"] = " ".join(out["name"].split())
    if not EMAIL.fullmatch(out["email"]):
        abort(400, "That email address doesn't look right.")
    return out


@app.get("/")
def home():
    return render_template("index.html", live=LIVE)


@app.get("/healthz")
def health():
    return jsonify(
        ok=True,
        reading="rules and gemini" if llm.enabled() else "rules",
        crm=crm.name() if crm.connected() else "demo",
        gemini=llm.last if llm.enabled() else "off",
    )


@app.post("/hooks/lead")
def webhook():
    """For a website form, Meta lead ads, n8n, Zapier or Make. The signature proves who sent it."""
    if not (LIVE and WEBHOOK_SECRET):
        abort(404, "The webhook is off in the demo.")
    stamp, given = request.headers.get("X-Timestamp", ""), request.headers.get("X-Signature", "")
    expected = hmac.new(WEBHOOK_SECRET.encode(), stamp.encode() + b"." + request.get_data(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(given.encode(), expected.encode()):
        abort(401, "The signature doesn't match.")
    if not stamp.isdigit() or abs(time.time() - int(stamp)) > 300:
        abort(401, "This request is too old.")
    data = request.get_json(silent=True)
    lead = clean(data)
    source_id = data.get("id")
    if not isinstance(source_id, str) or not 1 <= len(source_id) <= 100:
        abort(400, "Each enquiry needs a unique text id.")
    source_id.encode()
    with engine.connect() as db:
        number, new = engine.accept(db, "live", source_id, **lead)
    return jsonify(lead=number, new=new), 202


@app.post("/api/session")
def session():
    if LIVE:
        abort(404, "Not used here.")
    wanted = request.get_json(silent=True)
    market = wanted.get("market") if isinstance(wanted, dict) else None
    market = market if isinstance(market, str) and market in reading.MARKETS else MARKET
    token, old = secrets.token_urlsafe(24), time.time() - 86400
    with engine.connect() as db:
        if not allow(db, f"new:{visitor()}", 200, 600):
            abort(429, "Too many new demos. Try again in a few minutes.")
        expired = "(SELECT id FROM workspaces WHERE created<?)"
        db.execute(f"DELETE FROM log WHERE lead IN (SELECT id FROM leads WHERE workspace IN {expired})", (old,))
        for table in ("leads", "crm"):
            db.execute(f"DELETE FROM {table} WHERE workspace IN {expired}", (old,))
        db.execute("DELETE FROM workspaces WHERE created<?", (old,))
        db.execute(
            "INSERT INTO workspaces(id,market,visitor,created) VALUES(?,?,?,?)", (token, market, visitor(), time.time())
        )
        if SAMPLES:
            samples.fill(db, token, reading.MARKETS[market])
    return jsonify(token=token)


@app.get("/api/agency")
def agency():
    """What the screen needs to know about this agency. In the demo you can switch between two."""
    with engine.connect() as db:
        market = engine.market_of(db, workspace(db))
    return jsonify(
        code=market["code"],
        company=market["company"],
        tests=[]
        if LIVE
        else [
            {"label": label, "name": name, "email": email, "message": message}
            for label, name, email, message in market["tests"].values()
        ],
        homes=[
            {
                "name": h["name"],
                "find": h["short"],
                "head": f"{h['area']}, {h['bhk']} {market['bedroom']}, {reading.money(h['price'], market['currency'])}",
                "note": h["note"],
                "details": list(h["details"].values()),
            }
            for h in market["homes"]
        ],
        choices=[] if LIVE else [{"code": m["code"], "label": m["label"]} for m in reading.MARKETS.values()],
    )


@app.post("/api/leads")
def add():
    data = request.get_json(silent=True)
    lead = clean(data)
    copies = 2 if data.get("twice") is True else 1
    with engine.connect() as db:
        place = workspace(db)
        if not allow(db, place, 20, 60):
            abort(429, "That's a lot of enquiries. Wait a minute.")
        # The same words from the same person within a minute are a double click, not a second enquiry.
        twin = db.execute(
            "SELECT source_id FROM leads WHERE workspace=? AND email=? AND message=? AND created>?",
            (place, lead["email"], lead["message"], time.time() - 60),
        ).fetchone()
        source_id = twin["source_id"] if twin else secrets.token_hex(8)
        for _ in range(copies):
            number, _new = engine.accept(db, place, source_id, **lead)
    return jsonify(lead=number), 201


@app.get("/api/leads")
def leads():
    with engine.connect() as db:
        place = workspace(db)
        # Every change writes to the log, so its last line says whether anything moved since the screen last asked.
        rev = "{}-{}".format(
            *db.execute(
                """SELECT (SELECT max(log.id) FROM log JOIN leads ON leads.id=log.lead WHERE workspace=:w),
                                                   (SELECT crm_down FROM workspaces WHERE id=:w)""",
                {"w": place},
            ).fetchone()
        )
        if request.args.get("rev") == rev:
            return jsonify(rev=rev, same=True)
        # Everything still open, however old, plus the latest finished ones.
        rows = db.execute(
            """SELECT * FROM leads WHERE workspace=:w AND (status NOT IN ('sent','closed') OR crm='stuck' OR id IN
            (SELECT id FROM leads WHERE workspace=:w AND status IN ('sent','closed') ORDER BY id DESC LIMIT 100)) ORDER BY id DESC LIMIT 1000""",
            {"w": place},
        ).fetchall()
        logs = {}
        for r in db.execute(
            "SELECT * FROM log WHERE lead IN (SELECT value FROM json_each(?)) ORDER BY id",
            (json.dumps([r["id"] for r in rows]),),
        ):
            logs.setdefault(r["lead"], []).append({"text": r["text"], "ok": bool(r["ok"]), "at": r["at"]})
        total = db.execute(
            "SELECT count(*) FROM leads WHERE workspace=? AND status NOT IN ('sent','closed')", (place,)
        ).fetchone()[0]
        down = db.execute("SELECT crm_down FROM workspaces WHERE id=?", (place,)).fetchone()["crm_down"]
        saved = db.execute("SELECT count(*) FROM crm WHERE workspace=?", (place,)).fetchone()[0]
    keep = (
        "id",
        "name",
        "email",
        "message",
        "status",
        "step",
        "problem",
        "reply",
        "english",
        "sent",
        "agent",
        "follow",
        "note",
        "copies",
        "created",
        "ready",
        "closed",
        "sample",
        "crm",
        "crm_problem",
        "crm_tries",
    )
    return jsonify(
        rev=rev,
        now=time.time(),
        hidden=max(0, total - sum(r["status"] not in ("sent", "closed") for r in rows)),
        crm_name=crm.name(),
        crm_down=bool(down),
        ai=llm.enabled(),
        crm_records=saved,
        crm_waiting=sum(r["crm"] in ("waiting", "stuck") for r in rows),
        leads=[
            {
                **{k: r[k] for k in keep},
                "kind": reading.KINDS[r["kind"]][0] if r["kind"] else None,
                "urgent": r["kind"] == "complaint",
                "facts": json.loads(r["facts"]),
                "score": json.loads(r["score"]) if r["score"] else None,
                "log": logs.get(r["id"], []),
            }
            for r in rows
        ],
    )


@app.post("/api/crm")
def toggle_crm():
    """Demo only: lets a visitor break the CRM and watch what happens."""
    if LIVE:
        abort(404, "Demo only.")
    data = request.get_json(silent=True)
    down = data.get("down") if isinstance(data, dict) else None
    if not isinstance(down, bool):
        abort(400, "Say whether the CRM is down.")
    with engine.connect() as db:
        place = workspace(db)
        db.execute("UPDATE workspaces SET crm_down=? WHERE id=?", (down, place))
        if not down:  # it's back: save everything that was waiting now, not at the next try
            db.execute(
                "UPDATE leads SET crm='waiting', crm_due=? WHERE workspace=? AND crm IN ('waiting','stuck')",
                (time.time(), place),
            )
    return jsonify(ok=True)


@app.post("/api/skip")
def skip_ahead():
    """Demo only: two days pass, so a visitor can see the follow-ups."""
    if LIVE:
        abort(404, "Demo only.")
    with engine.connect() as db:
        place = workspace(db)
        if not allow(db, f"skip:{place}", 5, 60):
            abort(429, "Wait a minute before skipping ahead again.")
        due = db.execute(
            "UPDATE leads SET follow_due=? WHERE workspace=? AND status='sent' AND follow=0 AND follow_due IS NOT NULL",
            (time.time(), place),
        ).rowcount
        db.execute(
            "UPDATE leads SET created=created-172800, ready=ready-172800, closed=closed-172800 WHERE workspace=?",
            (place,),
        )
        db.execute("UPDATE log SET at=at-172800 WHERE lead IN (SELECT id FROM leads WHERE workspace=?)", (place,))
    return jsonify(due=due)


@app.post("/api/leads/<int:number>/rewrite")
def rewrite(number):
    """A new draft, for when the AI was busy or the reply isn't right."""
    with engine.connect() as db:
        place = workspace(db)
        if not allow(db, f"rewrite:{place}", 10, 60):
            abort(429, "That's a lot of new drafts. Wait a minute.")
        if not db.execute(
            "UPDATE leads SET status='working', step=2, ai_tries=0, due=? WHERE id=? AND workspace=? AND status='waiting' AND follow=0",
            (time.time(), number, place),
        ).rowcount:
            abort(409, "This enquiry has already moved on.")
        engine.note(db, number, "Asked for a new draft")
    return jsonify(ok=True)


@app.post("/api/leads/<int:number>/save")
def save_again(number):
    """Try the CRM again after it had given up."""
    with engine.connect() as db:
        if not db.execute(
            "UPDATE leads SET crm='waiting', crm_tries=0, crm_due=? WHERE id=? AND workspace=? AND crm='stuck'",
            (time.time(), number, workspace(db)),
        ).rowcount:
            abort(409, "This enquiry has already moved on.")
        engine.note(db, number, "Trying the CRM again")
    return jsonify(ok=True)


def still_doubted(number, reply):
    """The second check objected to some words, and they are still in the reply. That needs more than one click."""
    with engine.connect() as db:
        lead = db.execute("SELECT note FROM leads WHERE id=? AND workspace=?", (number, workspace(db))).fetchone()
    m = re.search(r"Read this part closely: “(.+?)”\. (.+?[.?!])(?: |$)", (lead and lead["note"]) or "")
    return f"“{m[1]}”. {m[2]}" if m and m[1] in reply else ""


def edited(number, reply):
    """A person's own words get the same check as the AI's. They can overrule it, because they may know more than the listing."""
    with engine.connect() as db:
        place = workspace(db)
        lead = db.execute("SELECT * FROM leads WHERE id=? AND workspace=?", (number, place)).fetchone()
        market = engine.market_of(db, place)
    if not lead or lead["status"] != "waiting" or reply == (lead["reply"] or "").strip():
        return []
    known = " ".join(
        [
            lead["message"],
            lead["reply"] or "",
            lead["sent"] or "",
            *(f["label"] for f in json.loads(lead["facts"]).values()),
        ]
    )
    return sorted(
        truth.untrue(reply, market["homes"], known, market)
        - truth.untrue(lead["reply"] or "", market["homes"], known, market)
        - {"length or tone"}
    )


@app.post("/api/leads/<int:number>/<action>")
def act(number, action):
    data = request.get_json(silent=True)
    allowed = {"approve": ("waiting",), "close": ("waiting", "held", "stuck"), "retry": ("stuck",)}.get(
        action
    ) or abort(404, "Unknown action.")
    reply = data.get("reply") if isinstance(data, dict) else None
    if action == "approve":
        if not (isinstance(reply, str) and 0 < len(reply.strip()) <= 4000):
            abort(400, "The reply is empty or too long.")
        reply.encode()
        if data.get("sure") is not True:
            if doubt := still_doubted(number, reply):
                return jsonify(
                    error=f"Look at this first: {doubt} Correct it, or send it anyway if you know it's right.",
                    check=True,
                ), 422
            doubts = edited(number, reply.strip())
            if doubts:
                return jsonify(
                    error="Your change says something the listing doesn't: "
                    + "; ".join(doubts[:4])
                    + ". Correct it, or send it anyway if you know it's right.",
                    check=True,
                ), 422
    marks = ",".join("?" * len(allowed))
    status = {"approve": "sending", "close": "closed", "retry": "working"}[action]
    with engine.connect() as db:
        place = workspace(db)
        # Changing the status first means a double click can't send two emails.
        lead = db.execute(
            f"UPDATE leads SET status=?, due=?, problem=NULL WHERE id=? AND workspace=? AND status IN ({marks}) RETURNING *",
            (status, time.time(), number, place, *allowed),
        ).fetchone()
        if not lead:
            abort(409, "This enquiry has already moved on.")
        if action == "approve":
            # Read here too: their latest message may have arrived a second ago and not be processed yet.
            newer = db.execute(
                "SELECT kind, message FROM leads WHERE workspace=? AND lower(email)=lower(?) AND id>?",
                (place, lead["email"], number),
            ).fetchall()
            if any(n["kind"] == "stop" or engine.reading.concern(n["message"]) == "stop" for n in newer):
                abort(409, "This person asked for no more contact, so nothing was sent.")
            if newer and lead["follow"]:
                abort(
                    409,
                    "They have written again since, so this follow-up isn't needed. Answer their new message instead.",
                )
        if action == "close":
            db.execute("UPDATE leads SET closed=? WHERE id=?", (time.time(), number))
            engine.note(db, number, "Closed without a follow-up" if lead["follow"] else "Closed without a reply")
        elif action == "retry":
            engine.note(db, number, "Trying again")
        company = engine.market_of(db, place)["company"]
    if action == "approve":
        try:
            how = engine.send(lead["email"], f"Your enquiry to {company}", reply.strip())
        except Exception:
            with engine.connect() as db:
                db.execute(
                    "UPDATE leads SET status='waiting', reply=?, problem=? WHERE id=?",
                    (
                        reply.strip(),
                        "The email may not have gone out. Check your sent folder before trying again.",
                        number,
                    ),
                )
                engine.note(db, number, "The email server had a problem", False)
            abort(502, "The email server had a problem. Check your sent folder before trying again.")
        with engine.connect() as db:
            # One follow-up, unless they only wanted to rent.
            due = (
                time.time() + engine.FOLLOW_UP
                if engine.FOLLOW_UP and not lead["follow"] and "purpose" not in json.loads(lead["facts"])
                else None
            )
            db.execute(
                "UPDATE leads SET status='sent', reply=?, sent=?, closed=?, follow_due=? WHERE id=?",
                (reply.strip(), reply.strip(), time.time(), due, number),
            )
            db.execute(
                "UPDATE leads SET crm='waiting', crm_tries=0, crm_due=? WHERE id=? AND crm='saved'",
                (time.time(), number),
            )  # the CRM should show what was said
            if reply.strip() != (lead["reply"] or "").strip():
                engine.note(db, number, "The draft was edited before it was approved")
            if data.get("sure") is True:
                engine.note(
                    db, number, "Approved in spite of a warning about something the listing doesn't say", ok=False
                )
            engine.note(
                db,
                number,
                "Reply approved. This demo doesn't send email" if how == "demo" else "Reply approved and sent",
            )
    return jsonify(ok=True)


def safe_cell(value):
    # Stops a message like "=HYPERLINK(...)" from running when the file is opened in Excel.
    value = str(value if value is not None else "")
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r")) else value


@app.get("/api/crm.csv")
def export():
    with engine.connect() as db:
        place = workspace(db)
        homes = {h["id"]: h["name"] for h in engine.market_of(db, place)["homes"]}
        records = [
            {
                **json.loads(r["record"]),
                **(
                    {}
                    if "Do not contact" in r["record"]
                    else {"status": {"sent": "Reply sent", "closed": "Closed"}.get(r["state"], "Open")}
                ),
                "reply": r["sent"] or "",
                "received_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created"])),
            }
            for r in db.execute(
                "SELECT crm.record, leads.created, leads.sent, leads.status AS state FROM crm JOIN leads ON leads.id=crm.lead WHERE crm.workspace=? ORDER BY crm.lead",
                (place,),
            )
        ]
    for item in records:
        item["home"] = homes.get(item.get("home"), "")
    columns = [
        "received_utc",
        "status",
        "name",
        "email",
        "type",
        "score",
        "level",
        "agent",
        "phone",
        "home",
        "budget",
        "offer",
        "bhk",
        "area",
        "timing",
        "visit",
        "loan",
        "purpose",
        "message",
        "reply",
    ]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["bedrooms" if c == "bhk" else c for c in columns])
    writer.writerows([safe_cell(r.get(c)) for c in columns] for r in records)
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=enquiries.csv"},
    )


if os.environ.get("RUN_WORKER", "1") == "1":
    for _ in range(3):  # claims are leased, so workers never take the same enquiry
        threading.Thread(target=engine.loop, daemon=True).start()

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
