"""Where enquiries are saved: HubSpot, any webhook (Google Sheets, Zapier, Make, n8n), or the demo's own table."""

import html
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
import zlib

HUBSPOT = os.environ.get("HUBSPOT_BASE_URL", "https://api.hubapi.com")
HUBSPOT_TOKEN = os.environ.get("HUBSPOT_TOKEN", "")
WEBHOOK = os.environ.get("CRM_WEBHOOK_URL", "")
# Optional: HubSpot properties you created, so you can filter and assign by them, such as "score=lead_score,agent=lead_agent,status=lead_reply".
FIELDS = dict(
    pair.split("=", 1) for pair in os.environ.get("HUBSPOT_FIELDS", "").replace(" ", "").split(",") if "=" in pair
)


class Down(Exception):
    """The CRM didn't take the record. The message says why, in words the office can use."""


def name():
    return "HubSpot" if HUBSPOT_TOKEN else "CRM"


def connected():
    return bool(HUBSPOT_TOKEN or WEBHOOK)


def contact(record):
    """HubSpot finds the person by email, so a second enquiry updates them instead of making a copy."""
    first, _, last = record["name"].partition(" ")
    # Only what they told us, so a second enquiry never blanks a surname or resets a status somebody has set by hand.
    properties = {
        "email": record["email"],
        "firstname": first,
        **({"lastname": last} if last else {}),
        **({"phone": record["phone"]} if record.get("phone") else {}),
        **{theirs: record[ours] for ours, theirs in FIELDS.items() if record.get(ours) not in (None, "")},
    }
    return {"inputs": [{"id": record["email"], "idProperty": "email", "properties": properties}]}


def timeline(record, person, news=False):
    """Each enquiry becomes a note on the person's timeline, so an older one is never overwritten. The approved reply follows as its own note."""
    lines = [
        record["message"],
        "",
        f"{record['type']}, {'score ' + str(record['score']) + ' (' + record['level'] + ')' if record['score'] is not None else 'held for a person'}. Assigned to {record['agent']}.",
        *record.get("summary", []),
    ]
    sent = [f"Reply sent, approved for {record['agent']}:", "", record.get("reply") or ""]
    if record.get("status") == "Do not contact":
        lines = ["DO NOT CONTACT. They asked for no more messages:", "", record["message"]]
    elif record.get("reply"):
        lines = sent if news else [*lines, "", *sent]
    return {
        "properties": {
            "hs_timestamp": int(time.time() * 1000),
            "hs_note_body": "<br>".join(html.escape(line).replace("\n", "<br>") for line in lines),
        },
        "associations": [
            {"to": {"id": person}, "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}]}
        ],
    }


def post(url, body, extra):
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **extra})
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, response.read()


def tame(value):
    """Automations often end in a spreadsheet, where "=HYPERLINK(...)" in a message would run."""
    return (
        "'" + value
        if isinstance(value, str)
        and value.lstrip("\u200b\ufeff \t\r\n").startswith(("=", "+", "-", "@", "＝"))
        and not re.fullmatch(r"\s*\+[\d ()-]+", value)
        else value
    )


def push(lead, record, news=False):
    try:
        if not HUBSPOT_TOKEN:
            post(
                WEBHOOK,
                {k: tame(v) for k, v in record.items()},
                {
                    "Idempotency-Key": f"lead-{lead}-reply-{zlib.crc32(record['reply'].encode())}"
                    if news
                    else f"lead-{lead}"
                },
            )
            return
        key = {"Authorization": f"Bearer {HUBSPOT_TOKEN}"}
        status, answer = post(f"{HUBSPOT}/crm/v3/objects/contacts/batch/upsert", contact(record), key)
        answer = json.loads(answer or b"{}")
        if status == 207 or answer.get("numErrors"):  # accepted the request but refused the person
            errors = answer.get("errors") or [{}]
            raise Down(f"HubSpot refused this record: {str(errors[0].get('message', 'no reason given'))[:120]}")
        post(f"{HUBSPOT}/crm/v3/objects/notes", timeline(record, answer["results"][0]["id"], news), key)
    except urllib.error.HTTPError as error:
        hint = ". Check the access token" if error.code in (401, 403) else ""
        raise Down(f"{name()} answered with error {error.code}{hint}") from error
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        LookupError,
        TypeError,
        AttributeError,
    ) as error:  # no answer, half an answer, or nonsense
        raise Down(f"{name()} didn't answer") from error
