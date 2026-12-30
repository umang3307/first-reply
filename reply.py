"""Writes the reply a person then approves. It answers what was asked, from the listing, and never fills a gap with a guess."""

import re

import reading
import truth
from reading import PRICE_TALK, TOPICS, language, matches, money, questions, topics

ORDINARY = re.compile(r"\b(price|cost|how much|kitn\w+|suggest|recommend|options|help)\b", re.I)


def joined(items, last=" and "):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + last + items[-1]


def details(homes, asked):
    """ "It faces east and has maintenance of ₹2,800 a month." Second value: what the listing doesn't say."""
    lines = []
    for home in homes:
        known = [home["details"][k] for k in asked if k in home["details"]]
        for i in range(len(known) - 1, 0, -1):  # "has A, has B" reads better as "has A, B"
            if known[i].startswith("has ") and known[i - 1].startswith("has "):
                known[i] = known[i][4:]
        if known:
            lines.append(f"{'It' if len(homes) == 1 else home['name']} {joined(known)}.")
    return lines, [k for k in asked if homes and not any(k in h["details"] for h in homes)]


def open_questions(message, asked):
    """Questions the listing doesn't answer. The reply promises to find out, and the person approving is told."""
    covered = [TOPICS[k] for k in asked]
    return [
        q
        for q in questions(message)
        if not reading.SENSITIVE.search(q)
        and not PRICE_TALK.search(q)
        and not ORDINARY.search(q)
        and not any(re.search(p, q, re.I) for p in covered)
    ]


def closest(facts, market):
    """The nearest home just over budget, so "nothing fits" isn't the end of the conversation."""
    if "budget" not in facts or not ("area" in facts or "bhk" in facts):
        return None
    areas = {facts["area"]["value"], facts["area"].get("also")} if "area" in facts else None
    near = [
        h
        for h in market["homes"]
        if h["price"] <= facts["budget"]["value"] * 1.2
        and (not areas or h["area"] in areas)
        and ("bhk" not in facts or facts["bhk"]["value"] <= h["bhk"] <= facts["bhk"].get("most", facts["bhk"]["value"]))
    ]
    return min(near, key=lambda h: h["price"], default=None)


TITLES = "dr prof col capt captain major maj lt brig gen adv justice rev father sister".split()
NOT_NAMES = "a the buyer broker agent info admin sales team test user customer client anonymous investor unknown na owner family home house".split()


def greeting(name):
    """ "Hi Asha,", "Hello Col. Singh,", or a plain hello when the name box holds a job title or a company."""
    words = re.sub(r"[^\w\s'.\u0900-\u097F-]", "", name).split()
    words = [w for w in words if w.lower().strip(".") not in ("mr", "mrs", "ms", "miss", "r", "shri", "smt", "nri")]
    proper = lambda w: w.capitalize() if w.islower() or w.isupper() and len(w) > 3 else w  # noqa: E731
    if len(words) > 1 and words[0].lower().strip(".") in TITLES:
        return f"Hello {words[0].strip('.').capitalize()}. {proper(words[-1])},"
    if not words or words[0].lower().strip(".") in NOT_NAMES or words[-1].lower() in ("buyer", "investor", "team"):
        return "Hello,"
    couple = re.match(r"([\w'\u0900-\u097F-]+) (?:&|and|aur) ([\w'\u0900-\u097F-]+)", name.strip(), re.I)
    return f"Hi {proper(couple[1])} and {proper(couple[2])}," if couple else f"Hi {proper(words[0])},"


def fit(facts):
    """Says what a home matches, never that it is what they described: they may have asked for more than we can check."""
    parts = [word for key, word in (("area", "area"), ("bhk", "size"), ("budget", "budget")) if key in facts]
    return f"your {joined(parts)}" if parts else "what you asked for"


def next_step(facts, homes):
    phone, visit = facts.get("phone"), facts.get("visit")
    call = f"I'll call you on {phone['value']}" if phone else None
    if visit and visit.get("when"):
        when = visit["when"]
        when = re.sub(
            r"\bkal\b", "tomorrow", re.sub(r"^(Today|Tomorrow|This|Next)", lambda w: w[0].lower(), when), flags=re.I
        )
        place = f" to {homes[0]['name']}" if len(homes) == 1 else ""
        return f"I've noted {when} for a visit{place}. " + (
            f"{call} to confirm." if call else "What number can I call you on to confirm?"
        )
    if visit:
        return "For the visit, which day and time suit you? " + (
            f"{call} to confirm." if call else "And what number can I call you on?"
        )
    if not homes:
        return f"{call} if something comes up." if call else None
    them = "them" if len(homes) > 1 else "it"
    if facts.get("timing", {}).get("value") == "someday":
        return f"There's no rush. If you'd like to see {them}, tell me a day and I'll arrange it."
    return f"Would you like to see {them}? " + (
        f"{call}, or you can send me a day that suits you."
        if call
        else "Tell me a day that suits you and I'll arrange it."
    )


def draft(name, facts, agent, message, market):
    show = lambda value: reading.money(value, market["currency"])  # noqa: E731
    homes, asked, paragraphs = matches(facts, market), topics(message), []
    thanks, sorry = "Thank you for getting in touch.", ""

    if facts.get("purpose"):
        paragraphs = [
            f"{thanks} We only sell homes and don't handle rentals, so I'd rather tell you now than waste your time.",
            "If you ever decide to buy, I'd be glad to help.",
        ]
        return finish(name, paragraphs, agent, market)

    if facts.get("loan", {}).get("value") is False:
        thanks = "Thank you for telling me, and I'm sorry the loan didn't come through."
        sorry = "I'm sorry the loan didn't come through. "
    named = "home" in facts
    if named and "offer" in facts:
        paragraphs.append(
            f"Thank you for your offer of {show(facts['offer']['value'])} for {homes[0]['name']}. The asking price is {show(homes[0]['price'])}. "
            "I'll put your offer to the owner and tell you what they say."
        )
    elif "offer" in facts:
        paragraphs.append(
            f"Thank you for your offer of {show(facts['offer']['value'])}. Which home is it for? The street name is enough, and then I'll put it to the owner."
        )
        homes = []
    elif named:
        home = homes[0]
        still = "is still on our list" if re.search(r"available|still", message, re.I) else f"is in {home['area']}"
        paragraphs.append(
            f"{home['name']} {still}. It's a {home['bhk']} {market['bedroom']} {market['home']} at {show(home['price'])}: {home['note']}."
        )
    elif len(homes) == 1:
        home = homes[0]
        paragraphs.append(
            f"{sorry}{home['name']} in {home['area']} matches {fit(facts)}. It's a {home['bhk']} {market['bedroom']} {market['home']} at {show(home['price'])}: {home['note']}."
        )
    elif homes:
        paragraphs.append(f"{sorry}Two homes match {fit(facts)}:")
        paragraphs.append(
            "\n".join(
                f"{h['name']}, {h['area']}: {h['bhk']} {market['bedroom']} at {show(h['price'])}, {h['note']}."
                for h in homes
            )
        )
    elif not facts and open_questions(message, []):
        paragraphs.append(
            f"{thanks} You asked “{open_questions(message, [])[0]}” I'll check and come back to you on that."
        )
        paragraphs.append(
            "If you're looking for a home, tell me your budget, the area and how many bedrooms, and I'll see what fits."
        )
    else:
        paragraphs += nothing_fits(facts, market, thanks, show)

    lines, missing = details(homes, asked)
    if lines:
        paragraphs.append(" ".join(lines))
    if "abroad" in facts:
        paragraphs.append(
            f"You gave your budget as {facts['abroad']['quote']}. Our homes are priced in {'rupees' if market['currency'] == 'INR' else 'dollars'}, so I'll work out what that comes to before we talk numbers."
        )
    if PRICE_TALK.search(message) and "offer" not in facts:
        paragraphs.append("On the price, I'll ask the owner and come back to you.")
    if "invest" in facts:
        paragraphs.append(
            "Since you're buying to invest, does rent or resale matter more to you? It changes which ones I'd suggest."
        )
    wanted = reading.demands(message, facts)
    if homes and wanted:
        paragraphs.append(f"You also said “{wanted[0]}”. I'll check that before we go any further.")
    unanswered = open_questions(message, [k for k in asked if k not in missing] if homes else [])
    if unanswered and facts:
        paragraphs.append(
            f"You also asked “{unanswered[0]}” I'll find out and tell you when we speak."
            if len(unanswered) == 1
            else f"You also asked {joined([f'“{q}”' for q in unanswered])} I'll find out and tell you when we speak."
        )
    if reading.SENSITIVE.search(message):
        paragraphs.append(
            "On what an area or its people are like, I'd rather not give you my opinion. Police and school websites publish figures by area, and it's worth visiting at different times of day."
        )
    step = next_step(facts, homes)
    if step:
        # Someone who has picked a time cares about that first. Everyone else wants to hear about the home.
        paragraphs.insert(
            0 if homes and facts.get("visit", {}).get("when") and "offer" not in facts else len(paragraphs), step
        )
    return finish(name, paragraphs, agent, market)


def nothing_fits(facts, market, thanks, show):
    area = facts.get("area", {}).get("value")
    if area and area not in market["areas"] and "also" not in facts["area"]:
        return [
            f"{thanks} We don't have homes in {area}. Ours are in {joined(list(market['areas']))}. Would any of those work for you?"
        ]
    missing = [
        q
        for k, q in (("budget", "your budget"), ("area", "the area you'd like"), ("bhk", "how many bedrooms you need"))
        if k not in facts and not (k == "budget" and "abroad" in facts)
    ]
    if missing and not ("budget" in facts and ("area" in facts or "bhk" in facts)):
        return [f"{thanks} So that I only send homes worth your time, could you tell me {joined(missing)}?"]
    near = closest(facts, market)
    wish = " ".join(
        x
        for x in (
            facts["bhk"]["label"] if "bhk" in facts else "",
            market["home"],
            f"in {facts['area']['label']}" if "area" in facts else "",
        )
        if x
    )
    out = [
        f"{thanks} I don't have a {wish} under {show(facts['budget']['value'])} today, and I won't send you ones that don't fit."
    ]
    out.append(
        f"The closest is {near['name']} in {near['area']} at {show(near['price'])}. It's over your budget, so I'm only mentioning it in case that can stretch. If not, shall I write as soon as something comes up?"
        if near
        else "Shall I write to you as soon as one comes up?"
    )
    return out


def finish(name, paragraphs, agent, market):
    return "\n\n".join([greeting(name), *paragraphs, f"Warm regards,\n{agent}\n{market['company']}"])


def warnings(message, market):
    """Things that can get an agent into trouble, whoever wrote the reply."""
    notes, us = [], market["code"] == "us"
    if reading.SENSITIVE.search(message) or reading.FAIR.search(message):
        notes.append(
            "Careful: they mention safety, schools, a disability, a voucher, or who lives there. "
            + (
                "Fair Housing law applies. Give no opinion on people or areas, add nothing about who lives there, and treat them like any other buyer."
                if us
                else "Give no opinion on people or areas."
            )
        )
    if not us and reading.PART_CASH.search(message):
        notes.append("Careful: they talk about paying part in cash. Don't agree to that in writing. Ask your manager.")
    return notes


def mentions(reply, item):
    """Is this open question really in the reply? The note must not claim more than the reply says."""
    words = [
        w[:5]
        for w in re.findall(r"[a-z]{4,}", item.lower())
        if w not in ("does", "whether", "about", "have", "with", "date", "rules")
    ]
    return truth.WILL_CHECK.search(reply) is not None and (not words or any(w in reply.lower() for w in words))


def checks(message, facts, market, extras, written):
    """What the person approving an AI reply should know first."""
    notes = []
    if facts.get("purpose"):
        return "They want to rent, and you only sell. The reply says so."
    notes += [
        f"Read this part closely: “{d['words']}”. {d['fix']}" if d["words"] else d["fix"]
        for d in written["doubts"][:2]
        if d["kind"] != "unanswered"
    ] + warnings(message, market)
    if written["unknown"]:
        said = f"{written['reply']} {written['english'] or ''}"
        covered, left_out = [], []
        for item in written["unknown"]:
            (covered if mentions(said, item) else left_out).append(item.rstrip("."))
        if covered:
            notes.append(
                f"Not in the listing: {joined(covered)}. The reply says you'll check, or you can add the answer now."
            )
        if left_out:
            notes.append(
                f"They also asked about something neither the listing nor this reply covers: {joined(left_out)}."
            )
    if "before" in facts:
        notes.append(f"They wrote before. From then: {facts['before']['label']}.")
    if claim := reading.claimed_price(message, facts, market):
        notes.append(
            f"They say {claim[1]['name']} is {claim[0]} now. The listing says {money(claim[1]['price'], market['currency'])}. Ask who told them."
        )
    if days := reading.closing_gap(message, facts, market):
        notes.append(f"They want to close in {days[0]} days. The listing says {days[1]}.")
    if PRICE_TALK.search(message) or "offer" in facts:
        notes.append("They want to talk about the price.")
    if written["english"]:
        notes.append("The reply is in their language. The English is below it.")
    elif written.get("theirs"):
        notes.append("The reply is in their language. There is no English version this time.")
    elif extras.get("language", "en") != "en":
        notes.append("They didn't write in English, but this reply is in English.")
    return " ".join(notes) or None


def follow_up(name, facts, agent, market):
    """The second message, written by the rules."""
    homes = matches(facts, market)
    about = f"{homes[0]['name']}" if len(homes) == 1 else "the homes I mentioned" if homes else "your search"
    return finish(
        name,
        [
            f"I wanted to check whether you had any more thoughts on {about}. If it isn't right, tell me what to change and I'll look again.",
            "If you'd rather not hear from me, just say so and I'll stop.",
        ],
        agent,
        market,
    )


def reminder(message, facts, market, why=""):
    """What the person approving should know before sending."""
    notes = [why] if why else []
    if facts.get("purpose"):
        return " ".join([*notes, "They want to rent, and you only sell. The reply says so."])
    notes += warnings(message, market)
    homes, asked = matches(facts, market), topics(message)
    left = open_questions(message, [k for k in asked if any(k in h["details"] for h in homes)])
    if left:
        notes.append(
            f"They asked {joined([f'“{q}”' for q in left])} It isn't in the listing. The reply promises to find out, or you can add the answer now."
        )
    wanted = reading.demands(message, facts)
    if wanted:
        notes.append(f"Check before sending: {joined([f'“{w}”' for w in wanted])}. The search can't check that.")
    if "before" in facts:
        notes.append(f"They wrote before. From then: {facts['before']['label']}.")
    if claim := reading.claimed_price(message, facts, market):
        notes.append(
            f"They say {claim[1]['name']} is {claim[0]} now. The listing says {money(claim[1]['price'], market['currency'])}. Ask who told them."
        )
    if days := reading.closing_gap(message, facts, market):
        notes.append(f"They want to close in {days[0]} days. The listing says {days[1]}.")
    if PRICE_TALK.search(message) or "offer" in facts:
        notes.append("They want to talk about the price.")
    spoken = language(message)
    if spoken:
        notes.append(f"They wrote in {spoken}. " + "This reply is in English.")
    return " ".join(notes) or None
