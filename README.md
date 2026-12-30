# First Reply

![An enquiry and its drafted reply](docs/preview.png)

Lead follow-up automation. Every enquiry is read, scored, given a drafted reply and saved to the CRM, and a person approves each reply before it goes out.

The demo has two made-up estate agencies, one Indian and one American, to show what changes from client to client: one file in `markets/` with the homes, areas, prices and people.

## What it does with an enquiry

- **Answers what was asked.** "What's the HOA, and is there a garage?" gets both, from the listing. If the listing doesn't say, the reply promises to find out and tells the person approving.
- **Never sends a sales pitch to the wrong person.** Complaints, opt-outs, other agents, sellers and spam are held, with the reason.
- **Shows its work.** Facts are highlighted in the customer's own words, the score lists its points, and the listing of every home the reply names is one click away.
- **Checks you too.** Change a price or add “it's a safe area”, and it asks before sending.
- **Knows whom you can't help.** Somebody who wants to rent, or an area you don't cover, is told so plainly and scores near zero.
- **Follows up once.** If nobody answers in two days, a short second message is drafted, and you approve it like the first. Not if they sent another enquiry, and never after an opt-out.
- **Tells you straight away** about a hot enquiry or an unhappy customer, in Slack or anything that takes the same message.
- **Doesn't wait for the CRM.** If it is down, the reply is still ready and the save keeps trying. The approved reply is added to the record, so the CRM shows what was said. Sellers, other agents and unhappy clients are saved too. Somebody who opts out is marked “Do not contact” if you already had them, and isn't saved if you didn't. A repeated enquiry or a double click has no effect.
- **Sends nothing without approval.**

## Run it

```
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000. No keys needed, and the demo never sends real email. Set `DEMO_PACE=0.7` to slow the steps down enough to watch.

## How it works

`reading.py` finds facts, scores them and decides who shouldn't get a reply. `reply.py` writes the draft. `engine.py` runs the steps and stores progress after each, so a restart carries on where it stopped; saving to the CRM is a separate queue. `crm.py` talks to HubSpot or any webhook. `app.py` is the web side.

With `GEMINI_API_KEY`, `mind.py` does the reading. It understands enquiries the rules can't ("lost my job so our approval dropped to 380k"). `pen.py` writes the reply in the customer's own language, with an English copy for the agent. Neither is taken on trust:

1. Every fact must quote the customer, and the quote must contain the number or place it is meant to prove.
2. `truth.py` checks each draft in code, in English, Hindi, Hinglish and Spanish: every price on the right home, every feature in that home's listing, no promises, no "your visit is confirmed", no opinion on how safe an area is.
3. A second AI call, which sees only the listing and the draft, looks for anything that doesn't match.
4. A draft that fails goes back with the reason. If it still fails, the plain rules write the reply and the note says so. If the second look has a doubt left, or couldn't run, the note tells the agent what to read closely.

Opt-outs and messages that try to give orders are recognised in code and never reach the AI. That list can't know every wording, so the AI looks for them too, and the real safeguard is that a person approves every reply. "No calls please, email me" is not an opt-out: that buyer still gets an answer. If a model is busy, the next one is tried, then the enquiry waits a few seconds and tries again, and only then do the rules write it. "New draft" asks the AI once more.

**Without a key there is no AI model involved.** The sample replies in the demo were written by this same code with Gemini on, and saved (`samples.py`).

`python -m pytest tests` runs 540 tests, including an outage, a crash midway, four workers at once, and more than a hundred true and false sentences about the homes in the demo.

`python evals/live.py` sends 50 messy enquiries to the live model (30 US, 20 Indian). The checks were written before the first run. The first complete run got **45 of 50**: one miss was a mistake in the check, the others were real, such as treating "do you accept housing vouchers" as a request to rent. Reading all 50 replies showed more than the score did: the facts were right, but many sounded like a form. So the writer now gets only the advice its message needs (`situation()` in `pen.py`). The second run got 46 of 50, and two of those four were good replies in words the check didn't expect. The version after that got 50 of 50, and a last run after the final review fixes got 49, with the voucher question misread again, so that one is now settled in code and not left to the model. This isn't a fair test any more, because the code was changed after reading the misses, and reading the replies of the 50 of 50 run still turned up three to fix: one listed the whole listing, one answered Hinglish in Hindi script, and one missed "prequalified at 440".

 Gemini and HubSpot have also been tested for real: two enquiries from one person made one HubSpot contact with two notes on its timeline.

## Settings

| Variable | What it does |
|---|---|
| `OWNER_PASSWORD` | Switches from demo to live. Required before connecting email or a CRM |
| `MARKET` | Which file in `markets/` to use. Default `in` |
| `HUBSPOT_TOKEN` | Saves people as HubSpot contacts, matched by email, with each enquiry as a note on their timeline. Needs the scopes to read and write contacts |
| `HUBSPOT_FIELDS` | Optional. HubSpot properties you made, so the office can filter by them: `score=lead_score,agent=lead_agent,status=lead_status_text` |
| `CRM_WEBHOOK_URL` | Or sends them anywhere else: Zapier, Make, n8n, or the Google Sheets script below |
| `WEBHOOK_SECRET` | Turns on `POST /hooks/lead` for website forms, n8n, Zapier or Make |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Real email. Gmail works with an app password |
| `GEMINI_API_KEY` | Turns the AI on. `GEMINI_MODEL` is a list, tried in order: `gemini-3.5-flash-lite,gemini-3.1-flash-lite`. `GEMINI_DAILY_LIMIT` (900) and `GEMINI_VISITOR_LIMIT` (60 a day each) protect the free quota. An enquiry takes three calls or more |
| `FOLLOW_UP_DAYS` | Days before the one follow-up is drafted. Default 2, `0` turns it off |
| `ALERT_WEBHOOK_URL` | A Slack incoming webhook, or any address that takes `{"text": "..."}` |

### Google Sheets

In the sheet, open Extensions > Apps Script, paste this, deploy it as a web app, and put its address in `CRM_WEBHOOK_URL`. Anyone who has that address can add rows, so keep it private.

```js
function doPost(e) {
  const r = JSON.parse(e.postData.contents);
  SpreadsheetApp.getActiveSpreadsheet().getSheets()[0].appendRow(
    [new Date(), r.name, r.email, r.phone, r.score, r.agent, r.message].map((v) => (/^[=+\-@]/.test(v) ? "'" + v : v)));
  return ContentService.createTextOutput("ok");
}
```

### Sending an enquiry in

```python
import hashlib, hmac, json, time, urllib.request
body = json.dumps({"id": "form-123", "name": "Asha", "email": "asha@example.com", "message": "2 BHK in Sector 62"}).encode()
stamp = str(int(time.time()))
sign = hmac.new(SECRET.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
urllib.request.urlopen(urllib.request.Request("https://YOUR-APP/hooks/lead", body,
    {"Content-Type": "application/json", "X-Timestamp": stamp, "X-Signature": sign}))
```

## Limits

The rules are written for property enquiries in English and Hinglish, with simple Hindi. Another industry needs its own `reading.py` and `reply.py`. Without Gemini, replies are in English. The app sends email but doesn't read your mailbox: if a buyer presses Reply, the answer is in your inbox, and the follow-up note reminds you to look there first. Everyone in the office shares one password. A webhook CRM should honour the `Idempotency-Key` header to rule out duplicates; if HubSpot saves a note but its answer gets lost, the retry adds the note again. No check catches every wrong word, which is why a person approves each reply. If the server dies while sending an email, that enquiry stays on "Sending" and isn't sent again. Run one server process on a host with a permanent disk. Free Render also blocks the usual email ports, so real email needs a paid plan or another host.
