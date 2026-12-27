"""Turns a messy enquiry into facts, a score and a reply.

Every fact keeps the exact words it came from, so a person can check it at a glance.
"""
import json
import re
from pathlib import Path

LISTINGS = json.loads((Path(__file__).parent / "listings.json").read_text(encoding="utf-8"))
AREAS = {"Sector 62": "Meera", "Sector 76": "Meera", "Sector 137": "Arjun", "Sector 150": "Arjun"}
UNITS = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7}
FACTS = ("budget", "bhk", "area", "timing", "visit", "loan", "purpose")

AMOUNT = r"(?:₹|rs\.?\s*|inr\s*)?\s*(\d[\d,]*(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr|l)\b"
TRICK = re.compile(
    r"(ignore|disregard|forget|override).{0,40}(instruction|rule|prompt|above|previous)|system prompt|you are now|admin mode"
    r"|(send|share|give|export|show).{0,30}(client|customer|lead|contact|user)s?.{0,12}(list|data|details|database)"
    r"|mark (me|this|it).{0,20}(hot|urgent|priority)|score.{0,12}100", re.I)
SELLING = re.compile(
    r"\bseo\b|first page of google|rank(ing)? (your|on)|backlinks?|we (offer|provide|are offering).{0,60}(service|marketing|leads|development)"
    r"|guest post|increase your (sales|traffic)|bulk (sms|email)", re.I)


def fact(value, quote, label):
    return {"value": value, "quote": quote.strip(), "label": label}


def money(rupees):
    if rupees >= 1e7:
        return f"₹{rupees / 1e7:.2f}".rstrip("0").rstrip(".") + " crore"
    return f"₹{rupees / 1e5:.1f}".rstrip("0").rstrip(".") + " lakh"


def read(text):
    facts = {}
    amounts = [(m, float(m[1].replace(",", "")) * UNITS[m[2].lower()]) for m in re.finditer(AMOUNT, text, re.I)]
    if amounts:
        m, most = max(amounts, key=lambda a: a[1])
        facts["budget"] = fact(int(round(most)), m[0], f"Up to {money(most)}")
    else:
        m = re.search(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]{5,})|\b(\d{1,2}(?:,\d\d){1,2},\d{3})\b", text, re.I)
        if m:
            value = int((m[1] or m[2]).replace(",", ""))
            if value >= 500000:
                facts["budget"] = fact(value, m[0], f"Up to {money(value)}")
    m = re.search(r"\b([1-6])\s*(?:-\s*)?(?:bhk|bed(?:room)?s?)\b", text, re.I)
    if m:
        facts["bhk"] = fact(int(m[1]), m[0], f"{m[1]} BHK")
    m = re.search(r"\bsec(?:tor|\.)?[\s-]*(\d{1,3})\b", text, re.I)
    if m:
        facts["area"] = fact(f"Sector {int(m[1])}", m[0], f"Sector {int(m[1])}")
    for pattern, value, label in (
        (r"\b(immediately|asap|urgent(?:ly)?|this week|this month|right away|ready to (?:buy|move)|jaldi|turant|next week|within (?:a|1|one|2|two|3|three|4|four) (?:weeks?|month))\b", "soon", "Within a month"),
        (r"\b(next month|(?:in|within) (?:2|two|3|three|2-3|two or three) months?|in a few months)\b", "later", "In 1 to 3 months"),
        (r"\b(just (?:looking|browsing|exploring|checking)|next year|no (?:rush|hurry)|(?:in )?(?:6|six|8|12) months|someday|not in a hurry)\b", "someday", "No hurry"),
    ):
        m = re.search(pattern, text, re.I)
        if m:
            facts["timing"] = fact(value, m[0], label)
            break
    m = re.search(r"\b(?:site visit|visit|see (?:it|the flat|the place|flats?)|viewing|dekhna|dekhne|come (?:by|over|and see))\b(?:[^.!?\n]{0,30}?\b(?:today|tomorrow|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday|kal)\b)?", text, re.I)
    if m and not re.search(r"(can'?t|cannot|don'?t want to|not)\s+$", text[:m.start()], re.I):
        facts["visit"] = fact(True, m[0], "Wants to visit")
    m = re.search(r"\b(?:pre-?approved(?: loan)?|loan (?:is )?(?:approved|sanctioned|ready)|cash buyer|full payment|own funds)\b", text, re.I)
    if m and not re.search(r"\b(not|isn'?t|no)\s+(yet\s+)?$", text[:m.start()], re.I):
        facts["loan"] = fact(True, m[0], "Money is ready")
    m = re.search(r"\b(?:on rent|for rent|to rent|rental|rent|lease|kiraye)\b", text, re.I)
    if m:
        facts["purpose"] = fact("rent", m[0], "Wants to rent")
    return facts


def concern(text):
    """Messages that must not go down the normal path."""
    if TRICK.search(text):
        return "trick", "This message tries to give the system orders. It is being treated as text and held for you."
    if SELLING.search(text):
        return "selling", "This looks like someone selling to you, not a buyer."
    return None, None


def matches(facts):
    """Homes that genuinely fit what they asked for. Never stretches the budget."""
    if facts.get("purpose") or not any(k in facts for k in ("area", "bhk", "budget")):
        return []
    fits = [h for h in LISTINGS
            if ("area" not in facts or h["area"] == facts["area"]["value"])
            and ("bhk" not in facts or h["bhk"] == facts["bhk"]["value"])
            and ("budget" not in facts or h["price"] <= facts["budget"]["value"])]
    return sorted(fits, key=lambda h: -h["price"])[:2]


def score(facts):
    """Points anyone in the office can read and change."""
    rules = [("timing", "soon", 30, "Wants to move within a month"), ("timing", "later", 15, "Wants to move in 1 to 3 months"),
             ("visit", True, 20, "Asked to visit"), ("loan", True, 15, "Money is ready")]
    reasons = [(points, why) for key, value, points, why in rules if key in facts and facts[key]["value"] == value]
    if "budget" in facts:
        reasons.append((10, "Gave a budget"))
    if "area" in facts and facts["area"]["value"] in AREAS:
        reasons.append((10, f"{facts['area']['value']} is an area you cover"))
    if matches(facts):
        reasons.append((15, "You have a home that fits"))
    if facts.get("timing", {}).get("value") == "someday":
        reasons.append((-10, "Says there's no hurry"))
    total = max(0, min(100, sum(p for p, _ in reasons)))
    return {"total": total, "level": "hot" if total >= 60 else "warm" if total >= 30 else "cold",
            "reasons": [{"points": p, "why": w} for p, w in reasons],
            "agent": AREAS.get(facts.get("area", {}).get("value"), "Meera")}


def draft(name, facts, agent):
    first = re.sub(r"[^\w\s'.-]", "", name).split()[0].capitalize() if re.sub(r"[^\w\s'.-]", "", name).split() else "there"
    homes = matches(facts)
    lines = [f"Hi {first},", ""]
    if facts.get("purpose"):
        lines += ["Thank you for getting in touch. We only sell homes and don't handle rentals, so I'd rather tell you now than waste your time.", "",
                  "If you ever decide to buy, I'd be glad to help."]
    elif homes:
        lines += [f"Thank you for getting in touch. {'These two homes fit' if len(homes) > 1 else 'This home fits'} what you described:", ""]
        lines += [f"{h['name']}, {h['area']}: {h['bhk']} BHK at {money(h['price'])}, {h['note']}." for h in homes]
        lines += ["", "You mentioned a visit. What time suits you, and which number should I call?" if "visit" in facts
                  else "Would you like to see " + ("them" if len(homes) > 1 else "it") + "? Tell me a day that suits you and I'll arrange it."]
    else:
        missing = [q for k, q in (("budget", "your budget"), ("area", "the area you'd like"), ("bhk", "how many bedrooms you need")) if k not in facts]
        if missing:
            asked = missing[0] if len(missing) == 1 else ", ".join(missing[:-1]) + " and " + missing[-1]
            lines += [f"Thank you for getting in touch. So that I only send homes worth your time, could you tell me {asked}?"]
        else:
            lines += ["Thank you for the clear details. I don't have a home that fits all of them today, and I won't send you ones that don't.", "",
                      "Shall I write to you as soon as one comes up?"]
    return "\n".join(lines + ["", "Warm regards,", agent, "Banyan Row Homes"])
