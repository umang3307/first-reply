"""First Reply: every enquiry read, scored, saved and answered, with a person approving each reply."""
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import threading
import time

from flask import Flask, Response, abort, jsonify, render_template, request

import engine
import llm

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
if (os.environ.get("SMTP_HOST") or engine.CRM_URL) and not LIVE:
    raise SystemExit("Set OWNER_PASSWORD before connecting real email or a real CRM.")
if LIVE:
    with engine.connect() as _db:
        _db.execute("INSERT OR IGNORE INTO workspaces(id,created) VALUES('live',?)", (time.time(),))
EMAIL = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


@app.after_request
def headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(400)
@app.errorhandler(401)
@app.errorhandler(404)
@app.errorhandler(409)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(502)
def problem(error):
    return jsonify(error=error.description), error.code


def allow(db, who, limit, seconds):
    now = time.time()
    db.execute("DELETE FROM hits WHERE at<?", (now - 3600,))
    if db.execute("SELECT count(*) FROM hits WHERE who=? AND at>?", (who, now - seconds)).fetchone()[0] >= limit:
        return False
    db.execute("INSERT INTO hits VALUES(?,?)", (who, now))
    return True


def workspace(db):
    if LIVE:
        ok = secrets.compare_digest(request.headers.get("X-Session", "").encode(), OWNER_PASSWORD.encode())
        if not ok:
            if not allow(db, f"login:{request.remote_addr}", 10, 300):
                abort(429, "Too many attempts. Wait five minutes.")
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
    return jsonify(ok=True, reading="rules and gemini" if llm.enabled() else "rules")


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
    with engine.connect() as db:
        number, new = engine.accept(db, "live", source_id, **lead)
    return jsonify(lead=number, new=new), 202


@app.post("/api/session")
def session():
    if LIVE:
        abort(404, "Not used here.")
    token, old = secrets.token_urlsafe(24), time.time() - 86400
    with engine.connect() as db:
        if not allow(db, f"new:{request.remote_addr}", 200, 600):
            abort(429, "Too many new demos. Try again in a few minutes.")
        expired = "(SELECT id FROM workspaces WHERE created<?)"
        db.execute(f"DELETE FROM log WHERE lead IN (SELECT id FROM leads WHERE workspace IN {expired})", (old,))
        for table in ("leads", "crm"):
            db.execute(f"DELETE FROM {table} WHERE workspace IN {expired}", (old,))
        db.execute("DELETE FROM workspaces WHERE created<?", (old,))
        db.execute("INSERT INTO workspaces(id,created) VALUES(?,?)", (token, time.time()))
    return jsonify(token=token)


@app.post("/api/leads")
def add():
    data = request.get_json(silent=True)
    lead = clean(data)
    copies = 2 if data.get("twice") is True else 1
    with engine.connect() as db:
        place = workspace(db)
        if not allow(db, place, 20, 60):
            abort(429, "That's a lot of enquiries. Wait a minute.")
        source_id = secrets.token_hex(8)
        for _ in range(copies):
            number, _new = engine.accept(db, place, source_id, **lead)
    return jsonify(lead=number), 201


@app.get("/api/leads")
def leads():
    with engine.connect() as db:
        place = workspace(db)
        rows = db.execute("SELECT * FROM leads WHERE workspace=? ORDER BY id DESC LIMIT 100", (place,)).fetchall()
        logs = {}
        for r in db.execute("SELECT log.* FROM log JOIN leads ON leads.id=log.lead WHERE workspace=? ORDER BY log.id", (place,)):
            logs.setdefault(r["lead"], []).append({"text": r["text"], "ok": bool(r["ok"]), "at": r["at"]})
        down = db.execute("SELECT crm_down FROM workspaces WHERE id=?", (place,)).fetchone()["crm_down"]
        saved = db.execute("SELECT count(*) FROM crm WHERE workspace=?", (place,)).fetchone()[0]
    keep = ("id", "name", "email", "message", "status", "step", "tries", "problem", "reply", "note", "copies", "created", "ready", "closed")
    return jsonify(crm_down=bool(down), crm_records=saved, leads=[
        {**{k: r[k] for k in keep}, "facts": json.loads(r["facts"]), "score": json.loads(r["score"]) if r["score"] else None,
         "log": logs.get(r["id"], [])} for r in rows])


@app.post("/api/crm")
def toggle_crm():
    """Demo only: lets a visitor break the CRM and watch what happens."""
    if LIVE:
        abort(404, "Demo only.")
    down = (request.get_json(silent=True) or {}).get("down")
    if not isinstance(down, bool):
        abort(400, "Say whether the CRM is down.")
    with engine.connect() as db:
        db.execute("UPDATE workspaces SET crm_down=? WHERE id=?", (down, workspace(db)))
    return jsonify(ok=True)


@app.post("/api/leads/<int:number>/<action>")
def act(number, action):
    data = request.get_json(silent=True) or {}
    allowed = {"approve": "waiting", "close": ("waiting", "held", "stuck"), "retry": "stuck"}.get(action) or abort(404, "Unknown action.")
    allowed = (allowed,) if isinstance(allowed, str) else allowed
    reply = data.get("reply") if isinstance(data, dict) else None
    if action == "approve" and not (isinstance(reply, str) and 0 < len(reply.strip()) <= 4000):
        abort(400, "The reply is empty or too long.")
    marks = ",".join("?" * len(allowed))
    status = {"approve": "sending", "close": "closed", "retry": "working"}[action]
    with engine.connect() as db:
        place = workspace(db)
        # Changing the status first means a double click can't send two emails.
        lead = db.execute(f"UPDATE leads SET status=?, tries=0, due=?, problem=NULL WHERE id=? AND workspace=? AND status IN ({marks}) RETURNING *",
                          (status, time.time(), number, place, *allowed)).fetchone()
        if not lead:
            abort(409, "This enquiry has already moved on.")
        if action == "close":
            db.execute("UPDATE leads SET closed=? WHERE id=?", (time.time(), number))
            engine.note(db, number, "Closed without a reply")
        elif action == "retry":
            engine.note(db, number, "Trying again")
    if action == "approve":
        try:
            how = engine.send(lead["email"], "Your enquiry to Banyan Row Homes", reply.strip())
        except Exception:
            with engine.connect() as db:
                db.execute("UPDATE leads SET status='waiting', reply=?, problem=? WHERE id=?",
                           (reply.strip(), "The email may not have gone out. Check your sent folder before trying again.", number))
                engine.note(db, number, "The email server had a problem", False)
            abort(502, "The email server had a problem. Check your sent folder before trying again.")
        with engine.connect() as db:
            db.execute("UPDATE leads SET status='sent', reply=?, closed=? WHERE id=?", (reply.strip(), time.time(), number))
            engine.note(db, number, "Reply approved. In this demo nothing is really emailed" if how == "demo" else "Reply approved and sent")
    return jsonify(ok=True)


def safe_cell(value):
    # Stops a message like "=HYPERLINK(...)" from running when the file is opened in Excel.
    value = str(value if value is not None else "")
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r")) else value


@app.get("/api/crm.csv")
def export():
    with engine.connect() as db:
        records = [json.loads(r["record"]) for r in db.execute("SELECT record FROM crm WHERE workspace=? ORDER BY lead", (workspace(db),))]
    columns = ["name", "email", "score", "level", "agent", "budget", "bhk", "area", "timing", "visit", "loan", "purpose", "message"]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    writer.writerows([safe_cell(r.get(c)) for c in columns] for r in records)
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=enquiries.csv"})


if os.environ.get("RUN_WORKER", "1") == "1":
    threading.Thread(target=engine.loop, daemon=True).start()

if __name__ == "__main__":
    app.run(port=int(os.environ.get("PORT", 5000)))
