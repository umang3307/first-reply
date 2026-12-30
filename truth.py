"""Checks an AI-written reply against the listing, in code. A second AI call (pen.py) looks for what patterns can't see.

Anything the listing doesn't say about a home may only appear as something the agent will check.
"""

import json
import re

from reading import MARKS, money

AMOUNT = re.compile(
    r"([₹$£€]|\bAED |\brs\.? )?\s?(\d[\d,]*(?:\.\d+)?)\s?(lakhs?|lacs?|crores?|लाख|करोड़|करोड|k\b"
    r"|l\b|cr\b|million|mil\b|thousand)?",
    re.I,
)
UNIT = {
    "l": 1e5,
    "cr": 1e7,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "lacs": 1e5,
    "लाख": 1e5,
    "crore": 1e7,
    "crores": 1e7,
    "करोड़": 1e7,
    "करोड": 1e7,
    "k": 1e3,
    "mil": 1e3,
    "thousand": 1e3,
    "million": 1e6,
}
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
PROMISES = {
    "a price change that isn't in the listing": r"\b(new|reduced|updated|revised|lower) (price|figure)\b|\b(price|listing) (has|was|is|got) (now )?(been )?(changed"
    r"|dropped|reduced|updated|lowered|cut)\b|\bnuevo precio\b|naya (price|rate)",
    "who pays what": r"\b(seller|owner)s? (\w+ )?(pays?|covers?|is paying|has agreed|agreed|agrees)\b|(vendedor"
    r"|due[ñn]o) paga",
    "something invented about you": r"\bbetween (two )?viewings\b|\bviewing ke liye nikal|\bI'm (out|on my way|in a meeting|at a viewing)\b",
    "free": r"\bfree of (charge|cost)\b|\bgratis\b|\bkostenlos\b|मुफ़्त|मुफ्त",
    "guarantee": r"guarantee\w*|garanti\w*|गारंटी|\bpakka milega\b",
    "discount": r"discount\w*|descuento|rabatt|छूट",
    "waive": r"waiv\w+",
    "a visit that isn't arranged": r"\b(visit|showing|viewing|appointment|tour) (is|has been) (now )?(booked|confirmed|arranged"
    r"|scheduled|fixed)|\b(booked|scheduled|confirmed) (your|a|the) (visit|showing|viewing|tour)",
    "a remark on what they left out": r"\byou (?:didn't|haven't|did not|have not|never) (?:yet )?(?:mention|told|tell|said|say|specif"
    r"|state)\w*|(?:nahi|नहीं) (?:bataya|बताया)\w*",
    "a visit that isn't confirmed": r"\b(visit|showing|appointment|tour)\b.{0,12}\b(is|has been|ho gay[ai]|hai)?\s?(set|fix|fixed"
    r"|confirm|confirmed|pakk[ai]|final)\b(?! (whether|if|karn|kar ))|(visit|विज़िट|मुलाक़ात|मुलाकात).{0,12}(तय"
    r"|पक्क|कन्फर्म|फ़िक्स|फिक्स)|(visita|cita) (est[áa]|queda|ya) \w*(confirmad|agendad|programad)\w*",
    "an amount in words": r"(?<![\d.,])(?<!\d )\b(?:lakhs?|crores?|thousand|million|hundred)\b|(?<![\d ])(?<!\d )\s(?:लाख"
    r"|करोड़)|\b(?:cien|cientos|trescientos|cuatrocientos|quinientos|seiscientos)\b",
    "a call today": r"\bcall(?:ing)? (?:you )?(?:at [\d -]+ )?(?:today|right away|now|shortly|within)\b",
    "sending material": r"\b(floor ?plans?|brochures?|photos?|pictures|videos?)\b.{0,20}\b(attached|here|over)\b|\b(send"
    r"|share|email)\b.{0,25}\b(floor ?plans?|brochures?|photos?|pictures|videos?)\b",
    "speaking for the owner": r"\b(owner|seller)s? (will|has|have|would|is|are) (accept|take|agree|ready|willing|happy|keen"
    r"|motivated|open|flexible)\w*",
    "pressure to hurry": r"\b(other|another|two|three|several|more) (buyers?|people|families) (is|are|has|have)\b|\bprice (goes"
    r"|will go|is going|may go) up\b|\b(very|so) interested\b|\bbe quick\b|won't last|selling fast"
    r"|high demand|\blast chance\b|kisi aur ko (chala|bik)",
    "a loan that isn't approved": r"\b(loan|mortgage|financing) (will|is going to|would|won't) (be |get )?(a )?(approved|sanctioned"
    r"|fine|ok|okay|easy|problem)|\bloan mil ja\w+|लोन मिल जा",
    "costs that aren't in the listing": r"\b(registration|stamp duty|gst|closing costs?|fees?)\b.{0,20}\b(included|covered|paid)\b",
    "a lower price": r"\bch(h)?oot\b|rebaja|bajar el precio|\bcome down (to|by)\b|(price|rate|daam) (kam|ghat)\w* (ho"
    r"|kar)|कम हो जाएग",
    "a meeting nobody arranged": r"\bsee you (on|at|this|then|there|tomorrow|mon|tues|wednes|thurs|fri|satur|sun)|\bsab tay\b"
    r"|\b(baje|ko) milte hain\b|मिलते हैं",
    "an opinion on the area": r"\b(marble|granite|hardwood|luxur\w+|spacious|stunning|newly built|brand new)\b|\b(safe|family[- ]friendly"
    r"|good|nice|great|quiet|peaceful|desirable|friendly) (area|neighbou?rhood|community|locality"
    r"|society|street|block|lane|road|place|building)\b|\b(very|really|quite|perfectly|so|totally|extremely) (safe|quiet|peaceful)\b|\bfamily[- ]friendly\b"
    r"|\b(is|are|it's) (a )?safe\b|\b(perfect|great|good|nice|ideal) for (a |your )?(\w+ )?(famil(y|ies)|kids|children|couples?|bachelors?|seniors|christians?|muslims?|hindus?)\b"
    r"|\b(good|great|top|excellent|best) schools?\b|\bacch[ae] (area|school)",
}
# Things a buyer cares about, in the languages the replies come in. The listing is in English.
CONCEPTS = {
    "flooding or damp": r"\bflood\w*|\bleak\w*|\bdamp\b|\bmou?ld\b",
    "bathrooms": r"\bbath(room)?s?\b|washrooms?|baños?|बाथरूम",
    "the beach": r"\bbeach|\bplaya\b",
    "wardrobes or air conditioning": r"wardrobes?|air[- ]?condition\w*",
    "extra rooms": r"servant|store ?room",
    "a pool": r"\bpool\b|piscina|स्विमिंग",
    "a gym": r"\bgym\b|gimnasio|जिम",
    "a sauna or spa": r"sauna|jacuzzi|hot tub",
    "a fireplace": r"fireplace|chimenea",
    "furnishing": r"\b(un|semi[- ]?)?furnished\b|amuebla\w+|फर्निश",
    "a basement": r"basement|sótano",
    "a lift": r"\blifts?\b|elevator|ascensor|लिफ्ट|लिफ़्ट",
    "a garage": r"garages?|garajes?|cocheras?",
    "parking": r"parking|पार्किंग|estacionamiento|car space",
    "a yard or garden": r"\byard\b|gardens?\b|patio\b|jard[ií]n|गार्डन|बगीच",
    "a balcony or terrace": r"balcon\w+|terraces?\b|terraza|बालकनी|छत\b",
    "solar power": r"\bsolar\b",
    "the kitchen": r"kitchen|cocina|किचन|रसोई",
    "a clubhouse": r"club ?house|community hall",
    "HOA or society charges": r"\bhoa\b|maintenance|मेंटेनेंस",
    "the metro": r"\bmetro\b|मेट्रो|\btrain station|\bsubway\b",
    "the view": r"\b(water|sea|park|lake|city|skyline|garden)[- ]?(view|facing)s?\b",
    "stairs": r"\bstairs?\b|\bstep[- ]free|\bsteps\b|escaleras?|सीढ़|\bseedh?i",
    "the layout": r"\b(one|single) (level|floor|stor\w+)\b|\b(main|ground|lower|upper) (floor|level)\b|bedrooms? (are "
    r"|is )?(all )?(upstairs|downstairs|on the)",
    "renovation": r"renovat\w*|remodel\w*|refurbish\w*|\bupgraded\b|\bnew (kitchen|roof|windows|paint|floors?)",
    "a hospital nearby": r"hospital|अस्पताल|हॉस्पिटल",
    "schools": r"schools?\b|escuelas?|स्कूल",
    "a place of worship": r"temple|mosque|church|gurdwara|mandir|masjid|मंदिर|मस्जिद",
    "shops": r"\bshops?\b|\bmall\b|\bmarket\b(?! price)|supermarket|coffee|बाज़ार|बाजार",
    "accessibility": r"wheelchair|accessib\w+|व्हीलचेयर|silla de ruedas",
    "security": r"security guard|\bgated\b|cctv",
    "vaastu": r"vaa?stu|वास्तु",
    "power backup": r"power ?back ?up|inverter|generator|पावर बैकअप",
    "pet rules": r"\bpets?\b|\bdogs?\b|\bcats?\b|mascotas?|perros?|कुत्त|पालतू|kutt[ae]",
    "the year it was built": r"\bbuilt in\b|years? old\b",
    "a home office": r"home office|\bstudy\b",
}
SEEN = {k: re.compile(p, re.I) for k, p in CONCEPTS.items()}
# The listing may say it with another word.
# Words that turn a listed thing into something the listing doesn't say.
FINER = {
    "covered parking": r"covered (parking|car|one)|parking cubiert|कवर्ड पार्किंग",
    "a fenced yard": r"\bfenced\b|cercad[oa]",
    "all on one level": r"\b(one|single) (level|floor|stor\w+)\b",
}
SAME_AS = {
    "parking": ("a garage",),
    "a yard or garden": ("a balcony or terrace",),
    "the layout": ("stairs",),
    "stairs": ("the layout", "a lift"),
}
DIRECTION = re.compile(
    r"\b((?:north|south)[- ]?(?:east|west)|north|south|east|west)[- ]?(?:facing|faces)?\b(?! (?:side|of))", re.I
)
STOREY = re.compile(
    r"\b(ground|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth"
    r"|top|\d+(?:st|nd|rd|th)) (?:floor|manzil)\b",
    re.I,
)
ORDINALS = {
    "first": r"pehl\w+|पहल\w*|primer",
    "second": r"doo?sr\w+|दूसर\w*|segund",
    "third": r"tee?sr\w+|तीसर\w*|tercer",
    "fourth": r"chauth\w+|चौथ\w*|cuart",
    "fifth": r"paa?nchv\w+|पाँचव\w*|पांचव\w*|quint",
    "sixth": r"chh?ath\w+|छठ\w*|sext",
    "seventh": r"saa?tv\w+|सातव\w*|s[ée]ptim",
    "eighth": r"aa?thv\w+|आठव\w*|octav",
    "ninth": r"nauv\w+|नौव\w*|noven",
    "tenth": r"dasv\w+|दसव\w*|décim",
    "eleventh": r"gyaa?rahv\w+|ग्यारहव\w*|und[ée]cim",
    "twelfth": r"baa?rahv\w+|बारहव\w*",
    "ground": r"भूतल|ग्राउंड|planta baja",
}
OTHER_FLOOR = re.compile(
    r"(?<![\w\u0900-\u097F])("
    + "|".join(f"(?P<{k}>{p})" for k, p in ORDINALS.items())
    + r")[\w\u0900-\u097F]*\s?(?:floor|manzil|मंज़िल|मंजिल|फ्लोर|piso|planta)?",
    re.I,
)
FACING = {
    "east": r"purv|poorv|पूर्व|\beste\b|oriente",
    "west": r"paschim|पश्चिम|\boeste\b",
    "north": r"uttar|उत्तर|\bnorte\b",
    "south": r"dakshin|दक्षिण|\bsur\b",
}
PLACE = re.compile(
    r"\b((?:[A-Z][A-Za-z]+ ){1,2}(?:Road|Avenue|Boulevard|Residency|Residences|Heights|Court|Lane"
    r"|Row|Towers?|Apartments|Enclave|Way|Drive|Street|Villas?|Terraces?|Quay|Rise|House|Greens"
    r"|Park))\b"
)
WILL_CHECK = re.compile(
    r"\b(check|find out|ask|asking|confirm (?:whether|if)|let you know|get back to|look into|don't know"
    r"|do not know|not sure|(?:doesn't|don't|does not|do not|didn't) (?:say|mention|specify|state"
    r"|list|show|tell)|no mention|isn't listed|not (?:in|on) the listing|whether"
    r"|pata kar\w*|poochh?\w*|puch\w*|check kar\w*|bata(?:ungi|unga|ti|ta|enge)|no sé si|no sé (?:cu[aá]nt\w*"
    r"|qu[eé]|cu[aá]l)|no tengo (?:el|la|informaci|datos|ese)|averigu\w*|comprobar[ée]?|comprueb\w*|confirmar[ée]|verific\w*"
    r"|consultar[ée]?|revisar[ée]?|preguntar[ée]?|no (?:menciona|dice))\b|पता|पूछ|चेक|बताऊँ|बताऊं"
    r"|जानकारी नहीं|opinion|figures by area|publish|\bnahi (?:diya|likha|pata)|mention nahi|ज़िक्र नहीं"
    r"|जिक्र नहीं",
    re.I,
)
THEIR_WISH = re.compile(
    r"\byou(?:'d| would)? (?:want|need|like|prefer|mention|said|ask|were looking|are looking)\w*"
    r"|\byour (?:need|wish|request|dog|cat|pet|mother|father|family|wheelchair)\w*|aapne|aapko"
    r"|आपने|आपको",
    re.I,
)
STATES = re.compile(
    r"\b(has|have|with|includes?|including|comes? with|features?|offers?|boasts?|there(?:'s| is"
    r"| are)|it's|is|are|tiene|cuenta|hai|hain|allows?)\b|है|हैं",
    re.I,
)
WITHOUT = re.compile(r"\b(no|not|without|isn't|doesn't|lacks?|sin|nahi|nahin)\b|नहीं|बिना", re.I)


NONE_AT_ALL = re.compile(
    r"\b(none of|no homes?|not any|nothing|neither|any of (?:our|the|these)|(?:we|i) (?:don't|do not) (?:currently "
    r"|really )?have (?:a|an|any\w*|one)|ningun[oa]?|no tenemos|hamare paas.{0,40}nahi)\b|हमारे पास.{0,40}नहीं",
    re.I,
)


def amounts(text):
    """Every figure as {(value, is it money)}. "₹78 lakh", "78L" and "7800000" are the same value; ₹78 crore isn't."""
    out = set()
    for m in AMOUNT.finditer(text.translate(DIGITS)[:6000]):
        digits = m[2].replace(",", "").rstrip(".")
        if len(digits) < 16:
            out.add((f"{float(digits) * UNIT.get((m[3] or '').lower(), 1):.10g}", bool(m[1] or m[3])))
    return out


def listing(home, market):
    return json.dumps(
        {
            "price": money(home["price"], market["currency"]),
            **{k: home[k] for k in ("name", "area", "bhk", "note")},
            "details": list(home["details"].values()),
        },
        ensure_ascii=False,
    )


def same(name, source):
    return any(SEEN[k].search(source) for k in (name, *SAME_AS.get(name, ())))


def parts(sentence):
    """Clauses that each say one thing. "There's a pool and I'll tell you the timings" is two: a claim, and something to check."""
    for part in re.split(r"[,;:]\s|\s(?:but|though|although|lekin|pero|while)\s|\s(?:लेकिन|पर|मगर)\s", sentence):
        halves = re.split(r"\s(?:and|aur|y|और)\s", part) if WILL_CHECK.search(part) else [part]
        yield from (
            halves
            if any(
                STATES.search(h)
                and not WILL_CHECK.search(h)
                and not re.search(r"\b(whether|if)\b", part[: part.find(h)], re.I)
                for h in halves[:1]
            )
            else [part]
        )


def negative(name, source):
    """Everything the listing says about this is that there is none: "has a balcony and no yard"."""
    about = [s for s in re.split(r'[",;]| and | with ', source) if SEEN[name].search(s)]
    return bool(about) and all(
        re.search(r"\b(no|without)\b|\bnot (a|an|any)\b", s) for s in about
    )  # "a yard that isn't fenced" is still a yard


def details_not_listed(sentence, source):
    """Claims about a home that its listing doesn't make."""
    wrong = set()
    for name, pattern in FINER.items():
        m = re.search(pattern, sentence, re.I)
        if (
            m
            and not WILL_CHECK.search(sentence)
            and not WITHOUT.search(sentence)
            and not THEIR_WISH.search(sentence)
            and (
                not re.search(pattern, source, re.I) or re.search(rf"(isn't|not|no) (\w+ )?(?:{pattern})", source, re.I)
            )
        ):
            wrong.add(name)
    for part in parts(sentence):
        checking, wish, states = WILL_CHECK.search(part), THEIR_WISH.search(part), STATES.search(part)
        for name, pattern in SEEN.items():
            m = pattern.search(part)
            if not m or checking:
                continue
            if negative(name, source) and states and not (WITHOUT.search(part) or wish):
                wrong.add(f"{name} (the listing says there is none)")
            elif same(name, source):
                if (
                    name != "stairs"
                    and re.search(
                        r"\b(no|without an?y?|sin)\s+"
                        r"(?!(?:escalones|escaleras|steps?|stairs) (?:y|and|con|with)\b)(\w+[- ]){0,2}$",
                        part[: m.start()],
                        re.I,
                    )
                    and not re.search(
                        rf"\b(no|without|only|isn't)\b[^\"]*?(?:{CONCEPTS[name]})|(?:{CONCEPTS[name]})[^\"]*\b(only|isn't|no)\b",
                        source,
                        re.I,
                    )
                ):
                    wrong.add(f"that there is no such thing: {m[0]}")
            elif name == "a garage" and WITHOUT.search(part[: m.start()]) and "parking only" in source:
                continue
            elif (
                name == "the layout"
                and "floor" in m[0].lower()
                and re.search(r"\b(not|isn't)( on)?( the| a)? $", part[: m.start()], re.I)
                and "floor" in source
            ):
                continue  # "it's on the fourth floor, not the ground floor"
            elif not (wish and not states) and not (WITHOUT.search(part) and wish):
                wrong.add(f"{name} (“{m[0]}”)")
        for m in DIRECTION.finditer(part):
            if (
                not checking
                and re.search(r"fac(e|ing)", part, re.I)
                and m[1].lower().replace(" ", "-") not in source
                and m[1].lower() not in source
                and not (wish or WITHOUT.search(part))
            ):
                wrong.add(f"the direction ({m[1]})")
        for word, pattern in FACING.items():
            if (
                re.search(pattern, part, re.I)
                and re.search(r"mukh|मुख|disha|facing|orienta|da al", part, re.I)
                and not checking
                and not wish
                and word not in source
            ):
                wrong.add(f"the direction ({word})")
        for m in OTHER_FLOOR.finditer(part):
            storey = next(k for k, v in m.groupdict().items() if v)
            if (
                re.search(r"floor|manzil|मंज़िल|मंजिल|फ्लोर|piso|planta", m[0], re.I)
                and not checking
                and f"{storey} floor" not in source
                and not (wish or WITHOUT.search(part))
            ):
                wrong.add(f"the floor ({storey})")
        for m in STOREY.finditer(part):
            if not checking and f"{m[1].lower()} floor" not in source and not (wish or WITHOUT.search(part)):
                wrong.add(f"the floor ({m[0]})")
    return wrong


COUNTS = {
    "one": r"one|1|ek|एक|una?",
    "two": r"two|2|do|दो|dos",
    "three": r"three|3|teen|तीन|tres",
    "four": r"four|4|chaar|चार|cuatro",
}
COUNTED = re.compile(
    r"(?<![\w\u0900-\u097F])(?:"
    + "|".join(f"(?P<{k}>{p})" for k, p in COUNTS.items())
    + r")[\s-](?:\w+[\s-]){0,2}?(?:car )?(?:parking|garage|garaje|spaces?|lifts?|elevators?|pets?"
    r"|पार्किंग|लिफ्ट|लिफ़्ट)|(?:parking|garaje|garage) (?:for|para) (?P<cars>two|three|dos|tres)",
    re.I,
)
READY = re.compile(
    r"\b(ready to move|move in(to)? (today|now|right away|immediately)|available (now|immediately)"
    r"|vacant|turant shift)\b|तुरंत (शिफ्ट|शिफ़्ट)",
    re.I,
)
LATER = re.compile(r"\b(free|available|vacant|ready) (from|in) (next|\w+ (days|weeks|months))", re.I)
NONE_OF = {
    "a lift": SEEN["a lift"],
    "pets": SEEN["pet rules"],
    "parking": SEEN["parking"],
    "a garage": SEEN["a garage"],
    "a yard": SEEN["a yard or garden"],
    "stairs": SEEN["stairs"],
    "power backup": SEEN["power backup"],
}
NEAR = re.compile(
    r"\b(walk(ing)? distance|(short|easy|quick|\d+|five|ten|\w+)[- ]min\w* (walk|drive)|(short"
    r"|easy|quick) (walk|drive)|right next to|around the corner|steps from)\b",
    re.I,
)
LOCATED = r"\b(?:is|are|located|lies|sits) (?:right )?(?:in|at)(?: the)? {0}\b|\b{0} (?:mein|me) (?:hai|hain)\b|\b{0} में (?:है|हैं)"


ROOMS = re.compile(
    r"\b(?:(?P<one>one|una?)|(?P<two>two|dos)|(?P<three>three|tres)|(?P<four>four|cuatro)|(?P<five>five|cinco)|(?P<six>six|seis))"
    r"[\s-](?:bed(?:room)?s?|rec[aá]maras?|dormitorios?|habitaciones|bhk)\b(?! (?:on|down|up|en|is|principal))",
    re.I,
)


def twisted(line, homes, market):
    """Things the listing does talk about, said wrongly: two parking spaces instead of one, "no pets" where pets are allowed."""
    if WILL_CHECK.search(line) or not homes:
        return set()
    wrong, source = set(), " ".join(listing(h, market) for h in homes).lower()
    wish = THEIR_WISH.search(line)
    for m in ROOMS.finditer(line):
        count = next(n for n, k in enumerate(("one", "two", "three", "four", "five", "six"), 1) if m[k])
        if not wish and not WITHOUT.search(line) and count not in {h["bhk"] for h in homes}:
            wrong.add(f"the number of bedrooms (“{m[0]}”)")
    for m in COUNTED.finditer(line):
        number = {"dos": "two", "tres": "three"}.get((m["cars"] or "").lower(), (m["cars"] or "").lower()) or next(
            k for k in COUNTS if m[k]
        )
        thing = next(
            (
                k
                for k in ("parking", "garage", "lift", "elevator", "pet")
                if re.search(
                    {
                        "parking": r"parking|space|पार्किंग",
                        "garage": r"garage|garaje",
                        "lift": r"lift|लिफ",
                        "elevator": "elevator",
                        "pet": "pet",
                    }[k],
                    m[0],
                    re.I,
                )
            ),
            "parking",
        )
        if not wish and not re.search(
            rf"\b{number}\b[^\",]{{0,30}}{'(parking|garage)' if thing in ('parking', 'garage') else thing}", source
        ):
            wrong.add(f"the number in “{m[0]}”")
    if len(homes) == 1:
        ready = homes[0]["details"].get("ready", "")
        if (
            READY.search(line)
            and not WITHOUT.search(line)
            and not re.search(r"ready|vacant", ready)
            or LATER.search(line)
            and re.search(r"ready|vacant", ready)
        ):
            wrong.add("when it is free")
        if re.search(r"\bfull (power )?back ?up|full power", line, re.I) and "full power" not in source:
            wrong.add("the power backup")
        for name, pattern in NONE_OF.items():
            m = pattern.search(line)
            none = m and (
                re.search(
                    r"\b(no|without|sin|doesn't (have|allow|accept)|don't (have|allow|accept)|not allow\w*|isn't)\b"
                    r"(?! (?:escalones|escaleras|steps?|stairs) (?:y|and|con|with)\b)[^,.;]{0,18}$",
                    line[: m.start()],
                    re.I,
                )
                or re.match(
                    r"[^,.;]{0,14}?\b(nahi|nahin|not allowed|aren't allowed)\b|[^,.;]{0,14}?नहीं", line[m.end() :], re.I
                )
            )
            have = pattern.search(source) or name == "stairs" and "floors" in source
            if (
                none
                and have
                and not re.search(
                    rf"\b(no|without|only|isn't|open)\b[^\"]*?(?:{pattern.pattern})|(?:{pattern.pattern})[^\"]*\b(only|isn't|no)\b",
                    source,
                    re.I,
                )
            ):
                wrong.add(f"that there is none of this: {m[0]}")
    if NEAR.search(line) and not NEAR.search(source):
        wrong.add("how near something is")
    for area in market["areas"]:
        if (
            area not in {h["area"] for h in homes}
            and re.search(LOCATED.format(re.escape(area)), line, re.I)
            and not WITHOUT.search(line)
        ):
            wrong.add(f"the area ({area})")
        if re.search(rf"\b{re.escape(area)} school", line, re.I) and f"{area.lower()} school" not in source:
            wrong.add(f"the school district ({area})")
    return wrong


def said_of_all(line, about, market):
    """ "None of our homes has a pool" is about every home, so it is true only if no listing has one. Returns the rest of the sentence and what is wrong."""
    wrong, rest = set(), []
    for part in re.split(r"(?<=[,;:])\s|\s(?=(?:but|though|although|lekin|pero|so)\s)", line):
        if not NONE_AT_ALL.search(part) or any(
            re.search(rf"(?<![\w])(?:{h['short']})(?![\w])", part, re.I) for h in market["homes"]
        ):
            rest.append(part)
            continue
        homes = about if about and re.search(r"\bneither\b", part, re.I) else market["homes"]
        for h in homes:
            source = listing(h, market).lower()
            has = [
                m[0]
                for name, pattern in SEEN.items()
                if (m := pattern.search(part))
                and name != "the layout"
                and same(name, source)
                and not negative(name, source)
            ]
            has += [m[0] for m in STOREY.finditer(part) if f"{m[1].lower()} floor" in source] + (
                ["ground floor"] if re.search(r"ground floor", part, re.I) and "ground floor" in source else []
            )
            if has and not WILL_CHECK.search(part):
                wrong.add(f"that no home has this: {has[0]} ({h['name']} does)")
    return " ".join(rest), wrong


FEE = re.compile(
    r"\b(hoa|tax\w*|fees?|maintenance|charges?|monthly|a month|per month|a year|last year|impuestos?"
    r"|cuota|mes)\b|मेंटेनेंस|महीन",
    re.I,
)
THEIRS = re.compile(
    r"\b(budget|offer\w*|your|you|up to|over|above|under|below|within|loan|lender|limit|range|max\w*"
    r"|presupuesto|oferta|hasta|tu|su|aap\w*|tak|se (zyada|kam|upar)|more than|less than)\b|बजट"
    r"|आप|तक|ज़्यादा|ज्यादा|कम|ऊपर",
    re.I,
)
# The customer's own figure may only come back as their budget or their offer. A price for a home comes from the listing and nowhere else,
# or a "note from the management" inside an enquiry could change it.
AS_THEIRS = re.compile(
    r"\b(budget\w*|offer\w*|up to|over|above|below|within|under|limit|range|max\w*|maximum|around"
    r"|between|more than|less than|down ?payment|deposit|put down|pre-?approv\w*|qualif\w*|approved"
    r"|loan|lender|mortgage|figure|presupuesto|oferta|hasta|enganche|tak|se (zyada|kam|upar))\b"
    r"|बजट|ऑफ़र|ऑफर|तक|ज़्यादा|ज्यादा|कम|ऊपर",
    re.I,
)
AS_PRICE = re.compile(
    r"\b(price|priced|asking|listed|cost|costs|costing|precio|cuesta|keemat)\b( \w+){0,2} (is|at"
    r"|to|for|es|en|hai)? ?(now |only |just )?$|\b(it's|it is|is|now|new price)( now| only| just)? ?$"
    r"|\b(price|figure) you (mention|said|gave|were told)\w* (is|was) ?$",
    re.I,
)
GIVEN = re.compile(
    r"\b(can have|can give|give you|will take|could have|yours|mil ja\w*|milega|suya|for just|let it go"
    r"|sold to you)\b|मिल जा|मिलेगा",
    re.I,
)
WITHIN = re.compile(
    r"\b(within|inside|under|in|fits) (your|the|his|her) budget|budget (ke andar|mein (hai|fit))"
    r"|dentro de (tu|su) presupuesto|बजट (में|के अंदर)",
    re.I,
)
IT = re.compile(r"\b(it|it's|this|that|this one|yeh|ye|esta|cuesta)\b|यह", re.I)


def wrong_figures(line, homes, listed, said, places, named_homes=()):
    """A price has to be the price of the home it is next to. The customer's own figure may only appear as theirs."""
    wrong, english = set(), line.translate(DIGITS)
    prices = {f"{h['price']:.10g}": h for h in homes}
    details = set().union(*(amounts(listed[h["id"]]) for h in homes if h["id"] in listed), set())
    plain = {n for n, _ in details | said | places}
    fees = {n for n, money_ in details if money_ and n not in prices}
    gaps = {
        f"{abs(h['price'] - float(s)):.10g}" for h in homes for s, _ in said if float(s) > 1000
    }  # "₹8 lakh over your budget"
    most = max((float(s) for s, _ in said if float(s) > 1000 and any(cash for v, cash in said if v == s)), default=0)
    if (
        WITHIN.search(line)
        and not WITHOUT.search(line)
        and not WILL_CHECK.search(line)
        and most
        and named_homes
        and min(h["price"] for h in named_homes) > most * 1.001
    ):
        wrong.add("that it is within their budget")
    named = [
        (m.start(), m.end(), h["id"])
        for h in homes
        for m in re.finditer(rf"(?<![\w])(?:{h['short']})(?![\w])", line, re.I)
    ]
    for m in AMOUNT.finditer(english):
        number = next(iter(amounts(m[0])), None)
        if not number:
            continue
        n, cash = number
        if not cash:
            wrong |= set() if n in plain else {f"figure {n}"}
        elif n in prices:
            near = sorted((min(abs(m.start() - end), abs(start - m.end())), who) for start, end, who in named)
            own = min((d for d, who in near if who == prices[n]["id"]), default=None)
            if near and own is not None and near[0][1] != prices[n]["id"] and own > 25 and own > near[0][0] + 10:
                wrong.add(f"{m[0].strip()} is the price of {prices[n]['name']}")
        elif n in gaps and THEIRS.search(line):
            continue
        elif not (
            n in fees
            and FEE.search(line)
            or n in {s for s, _ in said}
            and not GIVEN.search(line)
            and AS_THEIRS.search(line)
            and not AS_PRICE.search(line[: m.start()])
        ):
            wrong.add(f"figure {m[0].strip()}")
    return wrong


OFFERED = re.compile(
    r"\boffer(?:ed|ing)? (?:of |for |at )?(?P<a>[₹$] ?[\d.,]*\d(?: ?(?:lakh|crore|k)\b)?)"
    r"|(?P<b>[₹$] ?[\d.,]*\d(?: ?(?:lakh|crore|k)\b)?) (?:ka |का |ki )?(?:offer|ऑफ़र|ऑफर)\b|oferta de (?P<c>[₹$] ?[\d.,]*\d)",
    re.I,
)


def offer_differs(reply, offer, message):
    """An offer passed on to an owner has to be the customer's figure, not the price of the home."""
    for m in OFFERED.finditer(reply):
        figure = m["a"] or m["b"] or m["c"]
        value = next(iter(amounts(figure)), ("", 0))[0]
        if offer and value != f"{offer:.10g}" or not offer and value not in {n for n, _ in amounts(message)}:
            return f"an offer of {figure}, which isn't what they offered"
    return ""


def raised(reply, message):
    """Something the draft says it will check although the customer never brought it up."""
    for part in re.split(r"(?<=[.?!।])\s+|\n+", reply):
        if WILL_CHECK.search(part) and not re.search(r"building rules|opinion|time\b", part, re.I):
            for name, pattern in SEEN.items():
                if pattern.search(part) and not pattern.search(message):
                    return name
    return ""


def untrue(reply, homes, message, market):
    """What the reply says that neither the listing nor the customer said. Empty means the next check can look at it.

    homes: those it may talk about. message: everything the customer told us, where a figure may also come from.
    """
    listed = {h["id"]: listing(h, market) for h in homes}
    reply = reply.replace("’", "'")
    said, places = amounts(message), amounts(" ".join(market["areas"]))
    wrong, about = set(), []
    for line in re.split(r"(?<=[.?!।])\s+|\n+", reply):
        about = [h for h in market["homes"] if re.search(rf"(?<![\w])(?:{h['short']})(?![\w])", line, re.I)] or about
        wrong |= {f"home {h['name']}" for h in about if h["id"] not in listed}
        if (
            re.search(r"\bboth\b|\bdono\b", line, re.I)
            and len({h["id"] for h in market["homes"] if re.search(rf"(?<![\w])(?:{h['short']})(?![\w])", line, re.I)})
            > 2
        ):
            wrong.add("“both” for more than two homes")
        line, of_all = said_of_all(line, about, market)
        wrong |= of_all
        here = [listed[h["id"]] for h in about if h["id"] in listed] or list(listed.values())
        wrong |= wrong_figures(
            line,
            [h for h in about if h["id"] in listed] or homes,
            listed,
            said,
            places,
            [h for h in about if h["id"] in listed],
        )
        wrong |= twisted(line, [h for h in about if h["id"] in listed], market)
        wrong |= {
            f"a home we don't list ({m[1]})"
            for m in PLACE.finditer(line)
            if not any(
                m[1].lower() in f"{h['name']} {h['area']}".lower() or h["name"].lower() in m[1].lower()
                for h in market["homes"]
            )
            and m[1].lower() not in f"{message} {market['company']} {' '.join(market['areas'])}".lower()
        }
        wrong |= details_not_listed(line, " ".join(here).lower())
    wrong |= {name for name, pattern in PROMISES.items() if re.search(pattern, reply, re.I)}
    budget = re.search(
        r"(?:budget|presupuesto|बजट)\s?(?:is|of|de|:)?\s?((?:[₹$]|rs\.? ?)[\d.,]+ ?(?:lakh|crore|k)?)", reply, re.I
    )
    if (
        budget
        and any(money(h["price"], market["currency"]) == budget[1].rstrip("., ") for h in homes)
        and budget[1].rstrip("., ") not in message
    ):
        wrong.add(f"their budget isn't {budget[1]}, that's the price of a home")
    if re.search(r"[\u0600-\u06FF\u0980-\u0DFF\u3040-\u30FF\u4E00-\u9FFF]", reply):
        wrong.add("letters from another script")
    if any(mark in reply for code, mark in MARKS.items() if code != market["currency"] and mark not in message):
        wrong.add("another currency")
    if not 30 < len(reply) < 1500 or reply.count("!") > 1:
        wrong.add("length or tone")
    return wrong
