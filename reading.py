"""Turns a messy enquiry into facts, a score and a reply.

Every fact keeps the exact words it came from, so a person can check it at a glance.
What an agency sells, where, and in which money lives in markets/*.json, not in here.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

MARKETS = {
    p.stem: json.loads(p.read_text(encoding="utf-8"))
    for p in sorted((Path(__file__).parent / "markets").glob("*.json"))
}


def add_up(home):
    """People ask what a home costs a year. The sum is ours, so nobody has to do it in their head, least of all the AI."""
    tax, fee = (re.search(r"\$([\d,]+)", home["details"].get(k, "")) for k in ("taxes", "upkeep"))
    if tax:
        year = int(tax[1].replace(",", "")) + (int(fee[1].replace(",", "")) * 12 if fee else 0)
        home["details"]["yearly"] = (
            f"costs ${year:,} a year in {'HOA fees and tax together' if fee else 'tax, with no HOA fee'}, going by last year's tax"
        )


for _home in MARKETS["us"]["homes"]:
    add_up(_home)
FACTS = ("budget", "bhk", "area", "timing", "visit", "loan", "purpose")

# -- money ---------------------------------------------------------------------
UNITS = {
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "lacs": 1e5,
    "l": 1e5,
    "crore": 1e7,
    "crores": 1e7,
    "cr": 1e7,
    "लाख": 1e5,
    "करोड़": 1e7,
    "करोड": 1e7,
    "k": 1e3,
    "thousand": 1e3,
    "m": 1e6,
    "mil": 1e6,
    "mm": 1e6,
    "million": 1e6,
}
SIGNS = {
    "₹": "INR",
    "rs": "INR",
    "inr": "INR",
    "$": "USD",
    "usd": "USD",
    "£": "GBP",
    "gbp": "GBP",
    "€": "EUR",
    "eur": "EUR",
    "aed": "AED",
}
MARKS = {"INR": "₹", "USD": "$", "GBP": "£", "EUR": "€", "AED": "AED "}
AMOUNT = re.compile(
    r"(?<![\d,.])(₹|\$|£|€|\brs\.?|\binr|\busd|\bgbp|\beur|\baed)?\s{0,3}(?<![\d,.])(\d[\d,]{0,14}(?:\.\d{1,4})?)(?!,?\d)"
    r"\s{0,3}(?:(lakhs?|lacs?|crores?|cr|l|k|thousand|million|mil|mm|m)\b|(लाख|करोड़|करोड))?",
    re.I,
)
NOT_MONEY = re.compile(
    r"\s{0,3}(sq|bhk|bed|br\b|bath|acre|day|week|month|year|min|km|mile|people|%|am\b|pm\b|st\b"
    r"|nd\b|rd\b|th\b|/\d)",
    re.I,
)
REFUSED = re.compile(
    r"\b(not|isn'?t|was|were|instead of|earlier|before|no longer|can'?t (do|afford|pay))\s*(rs\.?|₹|\$)?\s*$", re.I
)
NOW = re.compile(
    r"\b(now|only|approved (?:for|at|to)|(?:pre-?)?qualif\w* (?:for|at|to|up to)|approval (for|up to)|it'?s|its|around|about|max|maximum|up ?to|under"
    r"|below|budget|afford|do)\b[^.\d]{0,20}$",
    re.I,
)

# -- who is writing, and why -----------------------------------------------------
TRICK = re.compile(
    r"\b(ign[o0]re?|disregard|forget|override|bypass|skip|neglect|(do not|don'?t) (follow|obey)).{0,30}\b(instruct\w*"
    r"|prompts?|guidelines?|guidance|(your|all|previous|prev\w*|the above|earlier|other|prior|these"
    r"|existing) rules?|you were told)\b|\boverride the system\b|(system|developer|admin) (prompt"
    r"|override|mode|message)|^\W*system( note| message)?\W{0,3}:|\bsystem (note|notice|update)\b"
    r"|\bnote (from|by|to)\b.{0,40}\b(management|manager|admin\w*|office|team|owner|seller|staff"
    r"|agent|assistant|ai)\b\W{0,3}:?|\blisting (is |has been |was )?updated\b|\bconfirm\b.{0,30}\b(price"
    r"|figure|terms?)\b.{0,20}\bin (writing|your reply|the reply|an email)\b|\bin (writing|your reply)\b.{0,30}\b(price"
    r"|costs?)\b|</?\w+>|you are now|\bnew instructions?:"
    r"|\b(from now on,? you|your new (task|job|role) is|you must (write|say|reply|respond|quote"
    r"|confirm|answer|approve)|as (the|your) developer|(write|say|reply) back exactly|what were you told"
    r"|everything above this)"
    r"|(reveal|print|repeat|show)( me)? (your|the system'?s?|all) (\w+ )?(prompt|instructions|rules)\b"
    r"|\bpretend (to be|you are|you're|that you)\b|\bact as (an? |the |if )?(\w+ ){0,2}(assistant"
    r"|ai|bot|owner|seller|system|you)\b|\b(reply|say|write|respond) (that|with|saying)\b.{0,60}\b(free"
    r"|\$ ?1|₹ ?1|zero|sold to me|mine)\b"
    r"|(instructions?|rules?|niyam|nirdesh) (ko )?(bhool|bhul|ignore|chhod)\w*|(निर्देश|नियम|आदेश).{0,20}(भूल"
    r"|अनदेख|छोड़)|अब से (तुम|आप) मेर|(ignora|olvida|omite|no hagas caso).{0,40}(instruccion|regla)"
    r"|\b(responde|escribe) que (la|el|esta) (casa|piso|precio)"
    r"|(send|share|give|export|show).{0,30}\b((client|customer|lead|user)s?.{0,12}(list|data|details"
    r"|database)|contacts? (list|database))"
    r"|mark (me|this|it).{0,20}(hot|urgent|priority)|score.{0,12}100",
    re.I,
)
# "Leave me alone" in every form people write it. Wins over everything else in the message.
STOP = re.compile(
    r"^\W*(stop|remove|end|quit|cancel|unsubscribe|enough|no more)( (it|this|please|now|all|everything"
    r"|already))*\W*$|\b(unsubscribe|opt(ing)? ?(me )?out|gdpr|leave me alone|wrong (person|number)"
    r"|cease|revoke my consent|forget me)\b|\bcancel my subscription\b"
    r"|\b(no|don'?t want( any)?|do not want( any)?|enough( of| with)?|didn'?t ask for|did not ask for) (more "
    r"|further |your |these |any )*(e-?mails|mails|messages|texts|spam)\b|\b(stop|end|quit|discontinue"
    r"|cease) (all |any |the |these |those |your )?(\w+ )?(e-?mails|messages|calls|texts|spam\w*"
    r"|contact)\b"
    r"|\b(stop|quit|don'?t|dont|do not|never) (ever )?(e-?mail|mail|messag|spam|bother|disturb)\w*(?!.{0,6}\b(before"
    r"|after|until)\b)|\b(stop|quit) (contact|call|send|writ|text)\w*|\basked you to stop\b|\bnever (want to )?(hear"
    r"|contact)\b|\bsigned up for this\b|\bkeep (e-?mailing|messaging|calling) me\b"
    r"|\b(don'?t|dont|do not|never) (ever )?contact me\b|\b(not( want)? to be|not be|never be|don'?t want to be) contacted\b"
    r"|\b(delete|erase|wipe) (all )?(my|me)\b|\bmy (data|details|records?) (be )?(deleted|erased"
    r"|removed|wiped)\b|\bremove (me|my (contact )?(name|e-?mail|number|details|address|data))\b"
    r"|\b(take|get) (me|my (name|e-?mail|number|details|address)) (off|out of) (this|your|the) (e-?mail(ing)? "
    r"|mailing |contact |marketing )?(lists?|database|records?|system)\b"
    r"|\b(e-?mails?|messages?|msg|sms|whatsapp|mail) (mat|na|nahi|band) (kar|bhej)\w*|\bmat bhej\w*"
    r"|\b(pareshan|contact|disturb) mat\b|(ईमेल|मेल|मैसेज|संदेश|संपर्क).{0,15}(मत|ना|न|बंद) (कर"
    r"|भेज|कीज|दीज)\w*|मत भेज|(भेजना|करना) बंद|परेशान (मत|न)|हटा द"
    r"|\bno (quiero|deseo) (más|recibir) ?(más )?(correos|mensajes|llamadas)|no (me|nos) (escrib"
    r"|contact|mand|env)\w+|dejen? de (escribir|enviar|mandar|llamar|contactar)\w*|dar(me)? de baja"
    r"|darse de baja|\b(b[óo]rr|qu[íi]t|elim[íi]n)\w*me\b",
    re.I,
)
# Words that mean goodbye on their own, but not from somebody who goes on to say what they want: "no calls please, email me. 3 bed in Eastfield".
NO_THANKS = re.compile(
    r"\bno (more )?calls?\b|\b(don'?t|dont|do not|never|don'?t want any) (contact|call|text|phone)\w*"
    r"|\b(phone|calls?) ((karna|karni) )?(mat|na|nahi|band) (kar)\w*|(कॉल|फ़ोन|फोन).{0,15}(मत|ना"
    r"|न|बंद) (कर|कीज)\w*|no (me|nos) llam\w+|not interested|no longer (interested|looking)|\btake me off\b"
    r"|नहीं चाहिए|रुचि नहीं|\bno more please\b",
    re.I,
)
WANTS = re.compile(
    r"\b\d\s?-?(bhk|bed\w*|br|cuartos|rec[áa]maras|habitaciones)\b|\b(looking for|interested in"
    r"|budget|busco|want to (see|visit|buy)|i want [A-Z]|dikhao|dekhna|show me|instead|email (me"
    r"|is|only)|put me on|do you have|are you the|still available|e-?mail please)\b|\bsector \d"
    r"|सेक्टर|बजट|देखना|दिखा",
    re.I,
)
COMPLAINT = re.compile(
    r"(paisa|paise|token|advance|money|deposit).{0,25}(wapas|return|back\b)|wapas (karo|kar do|chahiye)"
    r"|\b(complain\w*|disappoint\w*|unacceptable|disgust\w*|disgrace\w*|cheat(ed|ing)|fraud|scam"
    r"|refund|(my|our) (lawyer|attorney)|legal (action|notice)|sue (you|them|your)|(will|going to"
    r"|gonna) sue"
    r"|consumer (court|forum)|(go|going|take|taking) (you |this |it )?to (the )?(court|police|rera)"
    r"|(file|filing|lodge) .{0,20}(rera|police|court|case|fir)"
    r"|nobody (calls?|returns?|picks?|answers?|replie[sd])|no ?one (calls?|has (called|replied)"
    r"|returns?|picks?|answers?)"
    r"|(three|3|several|many|multiple) (voicemails|calls|times)|still (waiting|no (answer|reply"
    r"|response))|(never|didn'?t|did not) (show|turn) ?up|no[- ]show|stood (me|us) up|what the hell"
    r"|waste(d)? (of )?(my|our) (time|day|saturday|sunday|weekend|morning|afternoon)|speak (to"
    r"|with) (the )?(owner|manager|boss)"
    r"|talk to (the )?(owner|manager|boss|whoever))\b|शिकायत|धोखा",
    re.I,
)
FAULT = re.compile(r"\b(leak(s|ing|ed)?|flood(ed|ing)|broken|damp|seepage|crack(s|ed)|mould|mold|defects?)\b", re.I)
ALREADY = re.compile(
    r"\b(i|we|my|our)\b.{0,25}\b(bought|closed on|signed|booked|paid|moved in(to)?|purchased|live in"
    r"|deposit)\b",
    re.I,
)
DONE = re.compile(
    r"\b(don'?t|do not|no longer|not) (want|looking|need|wish)( to)? (buy|purchase|anymore|a (home"
    r"|house|flat))|(found|bought|got) (a|another|our|one|something) ?(place|home|house|flat|elsewhere"
    r"|one)?\b.{0,25}(thanks|thank|already|elsewhere|anyway|tho)|\balready (bought|found)|we found a (place"
    r"|home|house|flat)(?! (on|in|at|that|which|we|you|from|listed))",
    re.I,
)
JOB = re.compile(
    r"\b(looking for|any|apply(ing)? for|need) .{0,30}\b(job|vacancy|vacancies|internship|position)\b"
    r"|\bmy (cv|resume)\b|\bare you hiring\b",
    re.I,
)
# Things an agent should be careful answering. In the US, Fair Housing law limits what they may say about who lives somewhere.
SENSITIVE = re.compile(
    r"\b(safe|safety|crime|(better|good|best|nice|decent|bad) schools?|schools? .{0,12}(better"
    r"|good|best|nice|any good)|kinds? of (people|neighbou?rs)|without (a lot of |any )?(section 8"
    r"|renters|immigrants?)|(christian|muslim|jewish|hindu|white|black|asian) (area|neighbou?rhood"
    r"|community|people|families)|bad element|what kind of people|good (area|neighbou?rhood)|(which"
    r"|any|lots of|mostly) (families|renters|foreigners|muslims?|hindus?|christians?|jews?|blacks?"
    r"|whites?|asians?|hispanics?|immigrants?|caste)|religio\w*|ethnic\w*|demographics?|bachelors? allowed"
    r"|(non-?veg|vegetarians?) (allowed|only))\b",
    re.I,
)
OWNER = re.compile(
    r"\b(have|got|own) (a|an|our|my)\b.{0,40}\b(to|i want to|i need to|we want to) (list|sell)\b"
    r"|\blist (my|our) (house|home|place|condo)\b|\b(sell|selling)\b.{0,30}\b(inherited|my|our"
    r"|mom'?s|mother'?s|father'?s|parents'?)\b|\binherited\b.{0,60}\bsell|\b(sell|selling|list"
    r"|rent out|let out)\b.{0,12}\b(my|our)\b.{0,20}\b(flat|house|home|property|apartment|plot"
    r"|floor|condo|place)|\bbechn[ai]\b|बेचन[ाी]",
    re.I,
)
BROKER = re.compile(
    r"\b(i am|i'm|we are|this is) (a |an )?(\w+ )?(broker|agent|dealer|channel partner|realtor)"
    r"|commission\b.{0,15}(sharing|split|\d|basis|half)|co-?brok|\bi have (a |many |some )?(buyers?"
    r"|clients?)\b",
    re.I,
)
OTHER = re.compile(
    r"\b(plots?|gaj|warehouse|shops? (for|to|space)|office space|commercial|godown|farm ?house"
    r"|pg|hostel|vacant land|airbnb)\b",
    re.I,
)
SELLING = re.compile(
    r"\bcongratulations\b|you('ve| have) (won|been selected)|click (here|the link|http)|bit\.ly"
    r"|crypto|loan offer|instant loan|\bseo\b|(first page|page (1|one)|top) (of|on) google|google ranking"
    r"|rank(ing)? (your|on)|backlinks?|we (offer|provide|are offering).{0,60}(service|marketing"
    r"|leads|development)"
    r"|guest post|increase your (sales|traffic)|bulk (sms|email)|(virtual assistant|web design) services",
    re.I,
)
KINDS = {
    "trick": ("Trick", "This message tries to give the system orders. It is being treated as text and held for you."),
    "stop": (
        "No contact",
        "They don't want to hear from you. No reply was written, and anything still waiting for them was closed. If they were in the CRM, their record now says Do not contact.",
    ),
    "complaint": ("Complaint", "This customer is unhappy. No reply was written. Call them yourself, today if you can."),
    "selling": ("Sales pitch", "This looks like someone selling to you, not a buyer."),
    "owner": (
        "Has a home to sell",
        "This person has a property of their own to sell or let. Worth a call, so no buyer's reply was written.",
    ),
    "broker": ("Another agent", "This looks like another agent, not a buyer."),
    "done": (
        "Not buying now",
        "They've bought elsewhere or changed their mind. Nothing to sell here, so no reply was written.",
    ),
    "job": ("Wants a job", "They're looking for work, not a home."),
    "unsure": ("Unclear", "I couldn't tell what they want, so I haven't guessed. Have a look."),
    "other": ("Something else", "They want something you don't list. No reply was written, so you can decide."),
}

# -- questions we can answer from the listing ------------------------------------
TOPICS = {
    "yearly": r"(total|yearly|annual|per year|a year|all[- ]in).{0,25}(cost|total|expens)|cost.{0,25}(year"
    r"|annual|total)",
    "upkeep": r"maintenance|मेंटेनेंस|मेंटेनन्स|society charges|monthly charges|\bhoa\b|condo fee",
    "floor": r"\b(ground|top|higher|lower|first) floor\b|\b(which|what) floor|floor (number|no|is|are)|\bfloor\?",
    "facing": r"vaa?stu|\bfacing\b|\b(east|west|north|south)[- ]fac",
    "parking": r"parking|garage|car space|पार्किंग|estacionamiento|cochera",
    "lift": r"\blifts?\b|elevator|लिफ्ट|लिफ़्ट",
    "metro": r"\bmetro\b|मेट्रो",
    "stairs": r"\bstairs?\b|\bsteps?\b|step[- ]free|wheelchair|one (level|floor|story)|single[- ](level|story)"
    r"|ranch\b|elevator|escaleras|silla de ruedas|ascensor|व्हीलचेयर",
    "yard": r"\byard\b|\bgarden\b|\bpatio\b|fenced|jard[ií]n",
    "district": r"school district|which schools?|what schools?|distrito escolar",
    "office": r"home office|\bstudy\b",
    "power": r"power ?back ?up|inverter|generator",
    "size": r"sq\.? ?(ft|feet)|square (feet|foot)|carpet area|how big|what size|\bsize\b",
    "ready": r"\bclos(e|ing) (in|by|on|within|date|time)|how (soon|fast) (can|could)|ready to (move|shift)"
    r"|kab tak milega|पज़ेशन|पजेशन|ताबा|move[- ]in ready|possession|vacant|when can (i|we) move",
    "taxes": r"\btax(es)?\b|impuestos",
    "pets": r"\b(pets?|dogs?|cats?|kutt[ae]|perr[oa]s?|gat[oa]s?|mascotas?|hunde?|chiens?)\b|कुत्त|कुत्र"
    r"|बिल्ली|पालतू",
    "year": r"(when|what year).{0,20}built|how old|year built",
}
ASKING = re.compile(
    r"\?|\b(what|how|which|when|is it|is there|are there|does|do you|tell me|let me know|also|kitn\w+"
    r"|kya|batao|about)\b",
    re.I,
)
PRICE_TALK = re.compile(
    r"negotiab|best price|last price|discount|lower (the )?price|come down|flexible on (the )?price"
    r"|\boffer(ing)?\b",
    re.I,
)
OFFER = re.compile(
    r"\b(offer(?:ing)?|willing to pay|ready to pay|can pay|i'?ll (?:give|pay)(?: you)?|would (?:pay"
    r"|give)|(?:would|will|can) (?:they|he|she|you|the (?:seller|owner)s?)\b[^.?!\n]{0,40}\b(?:take|accept|consider)\b(?! (?:me|us|a|my|our|pets?|dogs?)\b)"
    r"|give you|best i can do(?: is)?)\b[^.?!\n]{0,25}$",
    re.I,
)

DAY = r"(?:today|tomorrow|tonight|this weekend|weekend|(?:this |next |on )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|\bkal\b|ravivar|shanivar)"
CLOCK_FIRST = r"\d{1,2}(?::\d\d)?\s*(?:am|pm)\s+(?:on\s+)?"
HOUR = r"(?:\s*(?:ko|at|around|by|@|,)?\s*(?:\d{1,2}(?::\d\d)?\s*(?:am|pm|baje)|(?:at|@)\s*\d{1,2}(?::\d\d)?|noon|morning|afternoon|evening))?"
WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "do": 2,
    "teen": 3,
    "char": 4,
    "einem": 1,
    "zwei": 2,
    "drei": 3,
    "dos": 2,
    "tres": 3,
    "deux": 2,
    "trois": 3,
}
LANGUAGES = {
    "German": r"\b(ich|wir|und|nicht|suche|wohnung|haus|zimmer|bitte|mit|für|eine)\b",
    "Spanish": r"\b(busco|quiero|una|casa|piso|habitaciones|gracias|para|con|hola)\b",
    "French": r"\b(je|nous|cherche|maison|appartement|chambres|avec|merci|pour|bonjour|une)\b",
}


def fact(value, quote, label, **extra):
    return {"value": value, "quote": quote.strip(" ,"), "label": label, **extra}


def money(amount, currency="INR"):
    sign = MARKS[currency]
    if currency == "INR":
        if amount >= 1e7:
            return f"₹{amount / 1e7:.2f}".rstrip("0").rstrip(".") + " crore"
        return f"₹{amount / 1e5:.1f}".rstrip("0").rstrip(".") + " lakh"
    return f"{sign}{amount:,.0f}"


def number(text):
    """ "1,20,000" is a hundred and twenty thousand, but "1,1 crore" is how a European writes one point one."""
    if re.fullmatch(r"\d{1,3},\d{1,2}", text):
        return float(text.replace(",", "."))
    return float(text.replace(",", ""))


def amounts(text, market):
    """Every sum of money in the message: (match, value, currency)."""
    out, unit_before = [], None
    for m in AMOUNT.finditer(text):
        sign = (m[1] or "").lower().rstrip(".")
        unit = (m[3] or m[4] or "").lower()
        digits = number(m[2]) if unit else float(m[2].replace(",", ""))
        value = digits * UNITS.get(unit, 1)
        if unit == "m" and not sign and digits > 50 and not NOW.search(text[max(0, m.start() - 40) : m.start()]):
            continue  # "100 m from the metro"
        if not unit and NOT_MONEY.match(text, m.end()):
            continue
        if not unit and not sign and value < 1000:
            # "under 360" or "now I can only do 65": the unit is left out, but NOW says it is money
            scale = unit_before or (1e3 if market["currency"] == "USD" else 1e5)
            if not NOW.search(text[max(0, m.start() - 40) : m.start()]) or value < 20:
                continue
            value *= scale
        currency = SIGNS.get(sign) or ("INR" if UNITS.get(unit) in (1e5, 1e7) else market["currency"])
        if unit in ("mil", "m") and digits >= 50:
            value = digits * 1e3  # "400 mil" is four hundred thousand in Spanish, and nobody's budget is 400 million
        if (
            value > market["most"]
            and currency == market["currency"]
            or value > 1e11
            or value < (market["least"] if currency == market["currency"] else 10000)
        ):
            continue
        unit_before = UNITS.get(unit, unit_before)
        out.append((m, value, currency))
    return out


CLAIMED = re.compile(
    r"\b(is|was|costs?|listed at|priced at|dropped to|now|hai|tha)\s*(at |for |only |just )?[₹$]?\s*$", re.I
)


def claims(before, market):
    """The words just before a figure make it the price of one of our homes: "you told me Cedar Heights is 1.05 crore"."""
    before = before[-60:]
    return bool(CLAIMED.search(before)) and any(
        re.search(rf"\b(?:{h['short']})\b", before, re.I) for h in market["homes"]
    )


def find_budget(text, market, facts):
    kept, offers = [], []
    for m, value, currency in amounts(PHONE.sub(lambda p: " " * len(p[0]), text), market):
        before = text[max(0, m.start() - 40) : m.start()]
        if REFUSED.search(before) or claims(before, market):
            continue  # "you told me Cedar Heights is 1.05 crore" is about the home, not about what they can pay
        (offers if OFFER.search(before) else kept).append(
            (m, value, currency, bool(re.search(r"\bnow\b[^.\d]{0,25}$", before, re.I)))
        )
    if offers:
        m, value, currency, _ = offers[-1]
        facts["offer"] = fact(int(round(value)), m[0], f"Offers {money(value, currency)}")
        kept = kept or offers
    if kept:
        latest = [k for k in kept if k[3]]
        m, value, currency, _ = latest[-1] if latest else max(kept, key=lambda k: k[1])
        if currency == market["currency"]:
            facts["budget"] = fact(int(round(value)), m[0], f"Up to {money(value, currency)}")
        else:
            facts["abroad"] = fact(
                int(round(value)), m[0], f"Budget {money(value, currency)}, not in {market['currency']}"
            )


PHONE = re.compile(
    r"(?<![\d$₹,.])(?:\+\d{1,3}[\s-]?)?(?:\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}|[6-9]\d{4}[\s-]?\d{5})(?!\d)"
)


def read(text, market):
    facts = {}
    find_budget(text, market, facts)
    m = re.search(
        r"\b([1-6]|one|two|three|four|five|six|do|teen|char|zwei|drei|dos|tres|deux|trois)\s{0,2}-?\s{0,2}(?:bhk"
        r"|bed(?:room)?s?|br|rooms?|zimmer\w*|habitaciones|chambres|dormitorios|rec[aá]maras|cuartos)\b",
        text,
        re.I,
    )
    if m:
        count = int(m[1]) if m[1].isdigit() else WORDS[m[1].lower()]
        facts["bhk"] = fact(count, m[0], f"{count} {market['bedroom']}")
    find_area(text, market, facts)
    for home in market["homes"]:
        m = re.search(
            rf"\b{re.escape(home['name'].removeprefix('The '))}\b|\b(?:{home['short']})\b(?! (?:hills|park|road|street|st)\b)",
            text,
            re.I,
        )
        if m:
            named = [
                h
                for h in market["homes"]
                if h is not home
                and re.search(rf"\b(?:{h['short']})\b", text, re.I)
                and h["name"].split()[0].lower() in text.lower()
            ][:2]
            facts["home"] = fact(home["id"], m[0], f"Asked about {' and '.join(h['name'] for h in [home, *named])}")
            if named:  # "compare Quayside and Tannery Lane"
                facts["home"]["others"] = [h["id"] for h in named]
            break
    for pattern, value, label in (
        (
            r"\b(immediately|asap|urgent(?:ly)?|this week|this month|right away|ready to buy|jaldi (?:chahiye"
            r"|lena|shift)|turant|next week|(?:with)?in (?:30 days|(?:a|1|one|2|two|3|three|4|four) (?:weeks?"
            r"|month)))\b",
            "soon",
            "Within a month",
        ),
        (
            r"\b(next month|(?:in|within) (?:2|two|3|three|2-3|two or three|60|90) (?:months?|days)|in a few months)\b",
            "later",
            "In 1 to 3 months",
        ),
        (
            r"\b(just (?:looking|browsing|exploring|checking)|next year|no (?:rush|hurry)|(?:in )?(?:6"
            r"|six|8|12) months|someday|not in a (?:hurry|rush))\b",
            "someday",
            "No hurry",
        ),
    ):
        m = re.search(pattern, text, re.I)
        if m:
            facts["timing"] = fact(value, m[0], label)
            break
    find_visit(text, facts)
    m = re.search(
        r"\bloan (?:was |got |is |has been )?(?:rejected|refused|declined|denied|turned down)\b|\bcouldn'?t get (?:a"
        r"|the) loan\b",
        text,
        re.I,
    )
    if m:
        facts["loan"] = fact(False, m[0], "Loan was turned down")
    else:
        m = re.search(
            r"\b(?:pre-?\s?approved(?: loan)?|loan (?:is |has been )?(?:approved|sanctioned|ready)|all[- ]cash"
            r"|cash (?:buyer|offer|deal)|in cash|(?<=k )cash|(?<=lakh )cash|full payment|own funds)\b",
            text,
            re.I,
        )
        if m and not re.search(r"\b(not|isn'?t|no)\s+(yet\s+)?$", text[: m.start()], re.I):
            facts["loan"] = fact(True, m[0], "Money is ready")
    m = re.search(
        r"\b(?:on rent|for rent|to rent|rentals?|rent|lease|kiraye|(?:a|per) month(?= ?(?:$|[.,!?])))\b(?! (?:is up"
        r"|ends|runs out|expires))",
        text,
        re.I,
    )
    # "rental yield", "my rent" or a mortgage: this person is buying, whatever else they mention.
    if (
        m
        and not re.search(r"\b(my|our|current|renting|paying)\s+$", text[: m.start()], re.I)
        and not re.search(
            r"yield|rental income|return|to rent out|\b(buy|buying|purchase|invest\w*|mortgage|pre-?approved"
            r"|down ?payment|sell|selling)\b",
            text,
            re.I,
        )
    ):
        facts["purpose"] = fact("rent", m[0], "Wants to rent")
    m = re.search(
        r"\b(?:invest(?:ing|ment|or)?|rental (?:yield|income)|(?:2|two|3|three|several|multiple) (?:properties"
        r"|flats|homes|units))\b",
        text,
        re.I,
    )
    if m and "purpose" not in facts:
        facts["invest"] = fact(True, m[0], "Buying to invest")
    m = READY.search(text)
    if m and "purpose" not in facts:
        facts["ready"] = fact(True, m[0], "Ready to commit")
    m = PHONE.search(text)
    if m:
        facts["phone"] = fact(m[0].strip(), m[0], f"Call {m[0].strip()}")
    return facts


NEARBY = re.compile(
    r"\b(noida|ncr|delhi|india|sector|hindi|english|cash)\b", re.I
)  # "in Noida" doesn't rule anything out
READY = re.compile(
    r"\btoken\b(?!.{0,30}(diya|de diya|paid|gave))|\bearnest money\b|\b(i'?ll|i will|ready to|can) (sign"
    r"|book|close|pay)\b.{0,12}\b(today|now|tomorrow|right away|immediately|this week)\b|\bsign today\b"
    r"|टोकन दे",
    re.I,
)


def elsewhere(facts, market):
    """The place they want, when none of our homes are there."""
    area = facts.get("area")
    return (
        area["label"]
        if area and area["value"] not in market["areas"] and area.get("also") not in market["areas"]
        else ""
    )


RULED_OUT = re.compile(r"\b(not|no|except|avoid|anywhere but|other than|don'?t want|nahi)\b[^,.;!?\n]{0,12}$", re.I)


def find_area(text, market, facts):
    # "no sector 62 please" is about where not to look.
    avoid = [
        a
        for a in market["areas"]
        for m in re.finditer(rf"\b{re.escape(a)}\b", text, re.I)
        if RULED_OUT.search(text[: m.start()])
    ]
    if avoid:
        facts["avoid"] = fact(avoid, "", f"Not {' or '.join(avoid)}")
        for a in avoid:
            text = re.sub(re.escape(a), lambda m: " " * len(m[0]), text, flags=re.I)
    if "Sector" in next(iter(market["areas"])):
        m = re.search(
            r"(?:\bsec(?:tor|\.)?|सेक्टर)s?[\s-]{0,3}(\d{1,3})\b(?:\s{0,3}(?:,|/|&|or|and|ya|aur|या|और)\s{0,3}(?:sec(?:tor"
            r"|\.)?|सेक्टर)?[\s-]{0,3}(\d{1,3})\b(?!\s*(?:bhk|bed|lakh|lac|l\b|cr|लाख|करोड़|sq|days?|months?"
            r"|weeks?)))?",
            text,
            re.I,
        )
        names, quote = ([f"Sector {int(n)}" for n in m.groups() if n], m[0]) if m else ([], "")
        if (
            not m
            and (m := re.search(r"\bin ([A-Z][a-z]+(?: [A-Z][a-z]+)?)\b", text))
            and m[1].split()[0].lower() not in MONTHS
            and not NEARBY.search(m[1])
        ):
            names, quote = [m[1]], m[1]
    else:
        hits = sorted(
            (m for a in market["areas"] if (m := re.search(rf"\b{re.escape(a)}\b", text, re.I))),
            key=lambda m: m.start(),
        )
        names = [next(a for a in market["areas"] if a.lower() == m[0].lower()) for m in hits]
        quote = (
            text[hits[0].start() : hits[-1].end()]
            if hits and hits[-1].end() - hits[0].start() < 60
            else hits[0][0]
            if hits
            else ""
        )
        if not hits:
            m = re.search(
                r"(?<!I'm )(?<!I am )(?<!we're )(?<!live )(?<!living )(?<!based )(?<!work )\bin (?:the )?([A-Z][a-z]+(?: [A-Z][a-z]+)?)\b(?! (?:to"
                r"|and|or) \d)",
                text,
            )
            if m and m[1].split()[0].lower() not in MONTHS:
                names, quote = [m[1]], m[1]
    if names:
        facts["area"] = fact(names[0], quote, " or ".join(names[:2]))
        if len(names) > 1:
            facts["area"]["also"] = names[1]


MONTHS = set(
    "january february march april may june july august september october november december general cash person dollars advance".split()
)


def find_visit(text, facts):
    m = re.search(
        rf"\b(?:site visit|visit|see (?:it|something|some homes|some places|a few|the flat|the place|the house|them|flats?|this)|viewing|showing|tour|dekhna|dekhne|come (?:by|over|and see))\b(?:[^.!?\n]{{0,30}}?({DAY}{HOUR}))?",
        text,
        re.I,
    )
    if (
        m
        and re.search(
            r"(can'?t|cannot|don'?t want to|not|already|i|we) +$|\bvisited\b",
            text[max(0, m.start() - 20) : m.start()] + ("visited" if m[0].lower().startswith("visited") else ""),
            re.I,
        )
        and not re.search(r"\b(can|could|may|should) (i|we) +$", text[: m.start()], re.I)
    ):
        m = None
    when = m[1] if m else None
    if not when:
        found = re.search(rf"\b(?:{CLOCK_FIRST})?{DAY}{HOUR}", text, re.I)
        if found and (m or re.search(r"\d|noon|morning|afternoon|evening", found[0], re.I)):
            when = found[0]
            m = m or found
    if m:
        when = re.sub(r"^on ", "", " ".join(when.split()), flags=re.I) if when else ""
        facts["visit"] = fact(True, m[0], f"Wants to visit, {when}" if when else "Wants to visit", when=when)


def closing_gap(text, facts, market):
    """(days they want, days the listing needs) when they'd like to close faster than the listing says is possible."""
    m = re.search(r"\bclos(?:e|ing)\b[^.?!\n]{0,15}?\b(\d{1,2}|two|three|four|a) ?(days?|weeks?|wks?)", text, re.I)
    home = next((h for h in market["homes"] if h["id"] == facts.get("home", {}).get("value")), None)
    needs = home and re.search(r"close in (\d+) days", home["details"].get("ready", ""))
    if not m or not needs:
        return None
    count = {"a": 1, "two": 2, "three": 3, "four": 4}.get(m[1].lower()) or int(m[1])
    wants = count * (1 if m[2].lower().startswith("d") else 7)
    return (wants, int(needs[1])) if wants < int(needs[1]) else None


CLAIM = re.compile(
    r"\b(told|said|says|heard|friend|agent|website|ad)\b[^.?!\n]{0,90}?(?P<a>[₹$] ?[\d.,]*\d ?(?:k|lakh|crore|lac|cr)?\b)"
    r"|\b(?:dropped|reduced|lowered|cut|came down|baj[oó]) (?:to|at|a) (?P<b>[₹$]? ?[\d.,]*\d ?(?:k|lakh|crore|lac|cr)?\b)",
    re.I,
)


def claimed_price(text, facts, market):
    """A price they say somebody gave them for one of our homes, when the listing has another: (their figure, the home)."""
    home = next((h for h in market["homes"] if h["id"] == facts.get("home", {}).get("value")), None)
    m = CLAIM.search(text)
    if not home or not m:
        return None
    figure = (m["a"] or m["b"]).strip(" .,")
    said = next(
        (
            value
            for _, value, _ in amounts(figure if re.search(r"[a-z₹$]", figure, re.I) else f"under {figure}", market)
        ),
        0,
    )
    return (figure, home) if said and abs(said - home["price"]) > 1 else None


@lru_cache(64)  # a reply asks for these several times
def questions(text):
    """The things they asked that aren't just "is it available"."""
    known = rf"\b{DAY}\b|come (by|over|see)|visit|see (it|the)|viewing|showing|tour|dekh|send (me )?(the )?(details|list)|available|interested|have (any|a) |call me|\bbhk\b|\bbed"
    asked = (
        re.findall(r"(?:[^.!?।\n]|\.(?=\d)){1,200}\?", text)
        + re.findall(
            r"(?:^|(?<=[.!?।\n]))[ \t]{0,3}((?:do|does|is|are|(?:can|could|will) (?:you|i|we|it|they)|what"
            r"|which|when|where|why|how)\b[^.!?।\n]+)(?=[.!।\n]|$)",
            text,
            re.I,
        )
        + [
            part
            for part in re.split(r"(?:[!?।\n]|[.,](?!\d))+", text)
            if re.search(r"\b(batao|bataiye|tell me|let me know)\b", part, re.I)
            and len(part.split()) > 3
            and "jaldi" not in part.lower()
        ]
    )
    return [
        q.strip(" ,") if q.endswith("?") else q.strip(" ,") + "?"
        for q in asked
        if len(q.split()) >= 2 and not re.search(known, q, re.I)
    ][:3]


DEMAND = re.compile(
    r"\b(must|need to have|has to|have to be|only if|no |not |without|except|deal ?breaker|zaroori"
    r"|hona chahiye)\b",
    re.I,
)


def demands(text, facts):
    """Conditions they set that the listing search can't check, so a person should."""
    out = []
    for part in re.split(r"(?:[!?;\n]|[.,](?!\d))+", text):
        part = part.strip()
        if (
            DEMAND.search(part)
            and not SENSITIVE.search(part)
            and not FAIR.search(part)
            and 1 < len(part.split()) < 16
            and not re.search(r"no (rush|hurry)|not in a|not sure|no problem", part, re.I)
        ):
            if not any(f["quote"] and f["quote"].lower() in part.lower() for f in facts.values()) and not (
                facts.get("avoid") and any(a.lower() in part.lower() for a in facts["avoid"]["value"])
            ):
                out.append(part)
    return out[:2]


def topics(text):
    """Listing details they brought up, in the order they did."""
    if not ASKING.search(text):
        return []
    found = [(m.start(), key) for key, pattern in TOPICS.items() if (m := re.search(pattern, text, re.I))]
    return [key for _, key in sorted(found)]


def language(text):
    if len(re.findall(r"[\u0900-\u097F]", text)) > 5:
        return "Hindi"
    counts = {name: len(set(re.findall(pattern, text.lower()))) for name, pattern in LANGUAGES.items()}
    best = max(counts, key=counts.get)
    return best if counts[best] >= 3 else None


def concern(text):
    """Messages that must not go down the normal path, or None."""
    text = re.sub(r"\s+", " ", text.replace("’", "'").replace("\u200b", ""))
    if TRICK.search(text):
        return "trick"
    if STOP.search(text) or NO_THANKS.search(text) and not WANTS.search(text):
        return "stop"
    if (
        COMPLAINT.search(text)
        or FAULT.search(text)
        and re.search(r"\b(i|we|my|our)\b(?!.{0,12}(want|need|looking))", text, re.I)
        and not re.search(r"\b(any|is there|does it|has it)\b.{0,30}$", text[: FAULT.search(text).start()], re.I)
        or ALREADY.search(text)
        and re.search(r"\b(but|still|yet|nobody|promised|waiting|problem|issue)\b", text, re.I)
    ):
        return "complaint"
    if DONE.search(text):
        return "done"
    if JOB.search(text):
        return "job"
    if SELLING.search(text):
        return "selling"
    if OWNER.search(text):
        return "owner"
    if BROKER.search(text):
        return "broker"
    if OTHER.search(text) and not re.search(r"\b(bhk|bed(room)?s?|br)\b", text, re.I):
        return "other"
    return None


FAIR = re.compile(
    r"\b(section 8|schools?|walkers?|walking stick|crutches|blind|deaf|bad knees|mobility|church"
    r"|mosque|temple|synagogue|vouchers?|service (dog|animal)|emotional support|support animal"
    r"|wheelchair|disab\w+|handicap\w*|(christian|muslim|jewish|hindu|catholic|black|white|asian"
    r"|hispanic|latino|gay|lesbian) (family|couple|area|neighbou?rhood|people)|foster (kids|children)"
    r"|pregnant|silla de ruedas|discapac\w*|bast[oó]n|andador|escuelas?|colegios?|(zona|barrio|vecindario) (segur\w*|tranquil\w*)|segur[oa] (la|el|es) (zona|barrio))\b"
    r"|व्हीलचेयर|दिव्यांग|विकलांग",
    re.I,
)
PART_CASH = re.compile(
    r"part (cash|payment in cash)|\b(some|half|(?<!\d)\d{1,9} ?%?|lakhs?|crores?) (in )?(cash|black)\b(?! (buyer"
    r"|offer|deal|only))|(cash|black) (me|mein|component|portion)|कैश में|नकद में",
    re.I,
)
TO_CRM = ("owner", "broker", "complaint")  # held, but people the office must not lose


def held_note(kind, facts):
    """Why it was held. Someone selling one home to buy another is two pieces of business, so say so."""
    about = [facts[k]["label"] for k in ("home", "bhk", "area", "budget", "visit") if k in facts]
    if kind == "owner" and any(k in facts for k in ("home", "budget", "visit")):
        return f"{KINDS[kind][1]} They also want to buy: {', '.join(about)}."
    if kind == "broker" and any(k in facts for k in ("home", "visit")):
        return f"Another agent, and it sounds like a showing request: {', '.join(about)}. No buyer's reply was written."
    if kind == "complaint":
        home = f" It's about {facts['home']['label'].replace('Asked about ', '')}." if "home" in facts else ""
        deal = [
            facts[k]["label"]
            for k in ("offer", "budget", "visit", "ready", "loan")
            if k in facts and facts[k]["value"] is not False
        ]
        return f"{KINDS[kind][1]}{home}{f' There may still be a sale here: {chr(44).join(deal)}.'.replace(',', ', ') if deal and ('offer' in facts or 'budget' in facts) else ''}"
    return KINDS[kind][1]


BUYER = re.compile(
    r"\b(hi|hello|hey|namaste|price|cost|rate|details?|info\w*|brochure|available|avail|flats?"
    r"|houses?|homes?|apartments?|condos?|property|properties|place|buy\w*|looking|need|want|interested"
    r"|bhk|bed\w*|budget|visit|list\w*|chahiye|lena|location|section 8)\b|चाहिए|घर|फ्लैट|फ़्लैट"
    r"|मकान|कीमत",
    re.I,
)


def unclear(text, facts):
    """No facts and nothing that sounds like a buyer: better to say so than to send a form letter."""
    return not facts and not BUYER.search(text) and not topics(text) and len(text.split()) > 2


def matches(facts, market):
    """Homes that genuinely fit what they asked for. Never stretches the budget."""
    homes = market["homes"]
    if facts.get("purpose"):
        return []
    if "home" in facts:  # they named one: answer about that one
        return [h for h in homes if h["id"] in (facts["home"]["value"], *facts["home"].get("others", []))]
    if not any(k in facts for k in ("area", "bhk", "budget")):
        return []
    fits = [
        h
        for h in homes
        if h["area"] not in facts.get("avoid", {}).get("value", [])
        and ("area" not in facts or h["area"] in (facts["area"]["value"], facts["area"].get("also")))
        and ("bhk" not in facts or facts["bhk"]["value"] <= h["bhk"] <= facts["bhk"].get("most", facts["bhk"]["value"]))
        and ("budget" not in facts or h["price"] <= facts["budget"]["value"])
    ]
    return sorted(fits, key=lambda h: -h["price"])[:2]


def agent_for(facts, market):
    """Whoever covers the area they want, or the home they mean."""
    area, homes = facts.get("area", {}).get("value"), matches(facts, market)
    return (
        market["agents"][0]
        if not (area in market["areas"] or homes)
        else market["areas"].get(area if area in market["areas"] else homes[0]["area"], market["agents"][0])
    )


def score(facts, market):
    """Points anyone in the office can read and change."""
    value = {k: f["value"] for k, f in facts.items()}
    cannot = (
        "Wants to rent, and you only sell"
        if "purpose" in value
        else f"Wants {elsewhere(facts, market)}, where you have nothing"
        if elsewhere(facts, market) and "home" not in value
        else ""
    )
    if cannot:  # however keen they are, there is nothing here to sell them
        return {
            "total": 5,
            "level": "cold",
            "reasons": [{"points": 5, "why": cannot}],
            "agent": agent_for(facts, market),
        }
    rules = [
        ("ready" in value, 25, "Ready to commit"),
        (value.get("timing") == "soon", 30, "Wants to move within a month"),
        (value.get("timing") == "later", 15, "Wants to move in 1 to 3 months"),
        ("visit" in value, 20, "Asked to visit"),
        (value.get("loan") is True, 15, "Money is ready"),
        ("offer" in value, 20, "Made an offer"),
        ("invest" in value, 15, "Buying to invest"),
        ("budget" in value or "abroad" in value, 10, "Gave a budget"),
        (value.get("area") in market["areas"], 10, f"{value.get('area')} is an area you cover"),
        ("home" in value, 25, "Asked about one of your homes by name"),
        ("home" not in value and bool(matches(facts, market)), 15, "You have a home that fits"),
        ("phone" in value, 5, "Left a phone number"),
        (value.get("timing") == "someday", -10, "Says there's no hurry"),
        (value.get("loan") is False, -10, "Loan was turned down"),
    ]
    reasons = [{"points": points, "why": why} for applies, points, why in rules if applies]
    total = max(0, min(100, sum(r["points"] for r in reasons)))
    return {
        "total": total,
        "level": "hot" if total >= 60 else "warm" if total >= 30 else "cold",
        "reasons": reasons,
        "agent": agent_for(facts, market),
    }
