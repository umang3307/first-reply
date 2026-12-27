# First Reply

Lead follow-up automation. Every enquiry is read, scored, saved to the CRM and answered, and a person approves each reply. The demo is set in a made-up estate agency, Banyan Row Homes.

**What makes it different**

- **Nothing gets lost.** Enquiries are saved first. If the CRM is down, they wait and retry. Try the "Break the CRM" switch.
- **Nothing happens twice.** A repeated enquiry or a double click has no effect.
- **You can see why.** Facts are highlighted in the customer's own words, and the score lists its reasons.
- **Hard to trick.** Messages that try to give the system orders are held for a person.
- **Nothing is sent without approval.**

## Run it

```
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. No keys needed, and the demo never sends real email. Set `DEMO_PACE=0.7` to slow the steps down enough to watch.

## How it works

`reading.py` holds the rules for facts, scores and replies. `engine.py` runs the steps *read, score, save, draft* and stores progress after each, so a restart carries on where it stopped. `app.py` is the web side.

If `GEMINI_API_KEY` is set, `llm.py` fills in facts the rules missed. Each must quote the customer's exact words, or it is dropped. **Without a key there is no AI model involved.**

`python -m pytest tests` runs 30 tests, including an outage, a crash midway and four workers at once. The Gemini and CRM tests use stand-in servers.

## Settings

| Variable | What it does |
|---|---|
| `OWNER_PASSWORD` | Switches from demo to live. Required before connecting email or a CRM |
| `WEBHOOK_SECRET` | Turns on `POST /hooks/lead` for website forms, n8n, Zapier or Make |
| `CRM_WEBHOOK_URL` | Where saved enquiries are sent |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Real email |
| `GEMINI_API_KEY` | Fills gaps in what the rules read |

## Sending an enquiry in

```python
import hashlib, hmac, json, time, urllib.request
body = json.dumps({"id": "form-123", "name": "Asha", "email": "asha@example.com", "message": "2 BHK in Sector 62"}).encode()
stamp = str(int(time.time()))
sign = hmac.new(SECRET.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
urllib.request.urlopen(urllib.request.Request("https://YOUR-APP/hooks/lead", body,
    {"Content-Type": "application/json", "X-Timestamp": stamp, "X-Signature": sign}))
```

## Limits

The rules are written for Indian property enquiries in English and Hinglish. Another industry needs its own `reading.py` and `listings.json`. A CRM connected by webhook should honour the `Idempotency-Key` header to rule out duplicates. If the server dies in the middle of sending an email, that enquiry stays on "Sending" and isn't sent again. Run one server process on a host with a permanent disk.
