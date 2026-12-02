"""Application-form logic: the fields read from the page, answers from profile.txt, answers from
ChatGPT for questions that need judgment, and matching every answer to the form's exact options.
Pure Python (no browser), so it can be tested.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Union

from .profile import Profile

Value = Union[str, bool, list]
CHOICE_KINDS = {"radio", "select", "checkbox_group", "listbox"}


@dataclass
class Field:
    id: int
    kind: str                    # text | textarea | select | radio | checkbox | checkbox_group | listbox
    label: str
    options: list[str] = field(default_factory=list)
    required: bool = False
    value: Any = ""              # what the page shows now
    refs: Any = None             # UI Automation controls (field, or option -> control)

    def describe(self) -> dict:
        d = {"id": self.id, "type": self.kind, "question": self.label, "required": self.required}
        if self.options:
            d["options"] = self.options
        if self.error:
            d["page_error"] = self.error + " (the previous answer was rejected - give a different, valid answer)"
        if self.searchable:
            d["note"] = "searchable list: any value may be typed" + \
                        (" (options shown are only the top-level folders)" if self.options else "")
        return d

    @property
    def error(self) -> str:
        r = self.refs if isinstance(self.refs, dict) else {}
        return str(r.get("error") or "")

    @property
    def searchable(self) -> bool:
        r = self.refs if isinstance(self.refs, dict) else {}
        return bool(r.get("search") or r.get("custom") == "prompt")


@dataclass
class Answer:
    value: Value
    source: str                  # "profile" | "ChatGPT" | "decline" | "consent"
    note: str = ""


# ------------------------------------------------------------------------------- option matching
YES = re.compile(r"^(yes|y|true|i am|i do|i will|i have|correct|agree|authorized)\b", re.I)
NO = re.compile(r"^(no|n|false|i am not|i do not|i don'?t|i will not|not)\b", re.I)
DECLINE = re.compile(r"decline|prefer not|don'?t wish|do not wish|not to (say|disclose|answer|self)|"
                     r"choose not|rather not|not specified|i don'?t want", re.I)


def _n(text: str) -> str:
    return re.sub(r"[^a-z0-9+$%]+", " ", str(text).lower()).strip()


US_STATES = {"al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california",
             "co": "colorado", "ct": "connecticut", "de": "delaware", "dc": "district of columbia", "fl": "florida",
             "ga": "georgia", "hi": "hawaii", "id": "idaho", "il": "illinois", "in": "indiana", "ia": "iowa",
             "ks": "kansas", "ky": "kentucky", "la": "louisiana", "me": "maine", "md": "maryland",
             "ma": "massachusetts", "mi": "michigan", "mn": "minnesota", "ms": "mississippi", "mo": "missouri",
             "mt": "montana", "ne": "nebraska", "nv": "nevada", "nh": "new hampshire", "nj": "new jersey",
             "nm": "new mexico", "ny": "new york", "nc": "north carolina", "nd": "north dakota", "oh": "ohio",
             "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania", "ri": "rhode island", "sc": "south carolina",
             "sd": "south dakota", "tn": "tennessee", "tx": "texas", "ut": "utah", "vt": "vermont", "va": "virginia",
             "wa": "washington", "wv": "west virginia", "wi": "wisconsin", "wy": "wyoming", "pr": "puerto rico"}
STATE_CODES = {v: k for k, v in US_STATES.items()}

TZ_OF_STATE = {}
for _z, _codes in {"Eastern": "ct de dc fl ga in ky me md ma mi nh nj ny nc oh pa ri sc tn vt va wv",
                   "Central": "al ar il ia ks la mn ms mo ne nd ok sd tx wi",
                   "Mountain": "az co id mt nm ut wy", "Pacific": "ca nv or wa", "Alaska": "ak", "Hawaii": "hi"}.items():
    for _c in _codes.split():
        TZ_OF_STATE[_c] = _z
TZ_PATTERNS = {
    "Eastern": r"eastern|new[_ ]york|detroit|indiana|\b(est|edt)\b|[-−]0?5:?00|utc-?5\b|gmt-?5\b",
    "Central": r"central|chicago|\b(cst|cdt)\b|[-−]0?6:?00|utc-?6\b|gmt-?6\b",
    "Mountain": r"mountain|denver|phoenix|arizona|\b(mst|mdt)\b|[-−]0?7:?00|utc-?7\b|gmt-?7\b",
    "Pacific": r"pacific|los[_ ]angeles|\b(pst|pdt)\b|[-−]0?8:?00|utc-?8\b|gmt-?8\b",
    "Alaska": r"alaska|anchorage|\bakst\b|[-−]0?9:?00",
    "Hawaii": r"hawaii|honolulu|\bhst\b|[-−]10:?00",
}
TIMEZONE = re.compile(r"time ?zone", re.I)


ZONE_STD_OFFSET = {"Eastern": -5, "Central": -6, "Mountain": -7, "Pacific": -8, "Alaska": -9, "Hawaii": -10}


def local_timezone() -> tuple[str, float, float]:
    """This computer's time zone: (US zone name or "", standard UTC offset h, current UTC offset h)."""
    std = -time.timezone / 3600
    now = -(time.altzone if time.daylight and time.localtime().tm_isdst > 0 else time.timezone) / 3600
    name = " ".join(time.tzname)
    zone = next((z for z, rx in TZ_PATTERNS.items() if re.search(rx, name, re.I)), "")
    if not zone:
        zone = next((z for z, o in ZONE_STD_OFFSET.items() if o == std), "")
    return zone, std, now


def _offset_of(option: str) -> Optional[float]:
    m = re.search(r"(?:gmt|utc)\s*([+\-−–])\s*(\d{1,2})(?::?(\d{2}))?", option, re.I)
    if not m:
        return 0.0 if re.search(r"\((gmt|utc)\)|^(gmt|utc)$|coordinated universal", option, re.I) else None
    sign = -1 if m.group(1) in "-−–" else 1
    return sign * (int(m.group(2)) + int(m.group(3) or 0) / 60)


# ---------------------------------------------------------------- education / employment (Greenhouse)
DEGREES = [   # (pattern in the profile, words of the site's option)
    (r"\b(ph\.?\s?d|doctor(ate)?|d\.?phil)\b", r"doctor|ph\.?\s?d"),
    (r"\b(m\.?b\.?a)\b", r"\bm\.?b\.?a|business administration|master"),
    (r"\b(m\.?\s?s\.?c?|m\.?a\.?|m\.?eng|master'?s?)\b", r"master"),
    (r"\b(b\.?\s?s\.?c?|b\.?a\.?|b\.?eng|b\.?tech|bachelor'?s?|undergrad)", r"bachelor"),
    (r"\b(a\.?a\.?|a\.?s\.?|associate'?s?)\b", r"associate"),
    (r"\b(high school|ged|diploma)\b", r"high school|secondary|ged"),
    (r"\b(j\.?d|juris)\b", r"juris|j\.?d"), (r"\b(m\.?d)\b", r"doctor of medicine|\bm\.?d\b"),
]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


def degree_option(options: list[str], raw: str) -> Optional[str]:
    """B.S. / BSc / Bachelor of Science / Bachelors -> the site's "Bachelor's Degree" option."""
    opt = best_option(options, raw)
    if opt:
        return opt
    for mine, theirs in DEGREES:
        if re.search(mine, raw, re.I):
            hits = [o for o in options if re.search(theirs, o, re.I)]
            if hits:
                return min(hits, key=len)
    return None


def _month_value(f: "Field", month: int) -> Optional[str]:
    if not month:
        return None
    if f.options:
        for o in f.options:
            on = _n(o)
            if on.startswith(MONTHS[month - 1][:3]) or on in (str(month), f"{month:02d}"):
                return o
        return None
    return f"{month:02d}"


def education_answer(f: "Field", label: str, profile: Profile) -> Optional["Answer"]:
    """School / Degree / Discipline / GPA / education dates (Greenhouse's Education block, Workday,
    iCIMS); employment dates of the current job."""
    sec = (f.refs or {}).get("section", "") if isinstance(f.refs, dict) else ""
    in_edu = bool(re.search(r"educat|school|degree|academic", sec, re.I))
    in_job = bool(re.search(r"employ|experience|work history|job", sec, re.I)) and not in_edu
    edu = profile.education()
    lab = label.lower()

    def ans(v, note="profile"):
        if v in (None, ""):
            return None
        if f.kind in CHOICE_KINDS and f.options:
            o = best_option(f.options, str(v))
            return Answer([o] if f.kind in ("checkbox_group", "listbox") else o, "profile") if o else None
        return Answer(v, "profile", note if note != "profile" else "")

    if re.search(r"^(school|university|college|institution|school name|name of (school|institution|university))\b", lab):
        v = edu.get("school")
        if f.kind in CHOICE_KINDS and f.options and v and not best_option(f.options, v):
            return None
        return ans(v) if v or f.kind not in CHOICE_KINDS else None
    if re.search(r"^(degree|degree type|level of education|highest (level of )?(education|degree)|education level)\b", lab):
        v = edu.get("degree")
        if not v:
            return None
        if f.kind in CHOICE_KINDS and f.options:
            o = degree_option(f.options, v)
            return Answer([o] if f.kind in ("checkbox_group", "listbox") else o, "profile", "degree") if o else None
        return Answer(v, "profile")
    if re.search(r"^(discipline|major|field of study|area of study|concentration|specialization)\b", lab):
        return ans(edu.get("major"))
    if re.search(r"\bgpa\b|grade point", lab):
        return ans(edu.get("gpa"))
    if re.search(r"graduation (year|date)|year of graduation|grad(uation)? year", lab):
        return ans(edu.get("end_year"))
    m = re.search(r"^(start|end|from|to)( date)?\s*(month|year)?\s*$|^(start|end) (month|year)$", lab)
    if m and (in_edu or in_job):
        which = "start" if re.search(r"start|from", lab) else "end"
        part = "month" if "month" in lab else ("year" if "year" in lab else "")
        src = edu if in_edu else profile.current_job()
        month, year = src.get(f"{which}_month") or 0, src.get(f"{which}_year") or ""
        if part == "month":
            v = _month_value(f, int(month or 0))
            return Answer(v, "profile") if v else None
        if part == "year":
            return ans(year)
        if year:
            return Answer(f"{int(month or 1):02d}/{year}", "profile")
    if in_job and re.search(r"^(company|employer|company name|employer name)\b", lab):
        return ans(profile.get("current company", "current employer", "company"))
    if in_job and re.search(r"^(title|job title|position|role)\b", lab):
        return ans(profile.get("current title", "title", "role"))
    return None


def timezone_answer(f: "Field", profile: Profile) -> Optional["Answer"]:
    """Time zone: the profile's `Timezone:` line, else this computer's time zone, else the zone of the
    profile's state; if the list has none of these, a neutral option (UTC / GMT / prefer not to say)."""
    own = profile.get("timezone", "time zone")
    zone, std, now = local_timezone()
    how = "your computer's time zone"
    if not zone and not own:
        st = _n(profile.address_parts().get("state") or "")
        code = st if st in US_STATES else STATE_CODES.get(st, "")
        zone, how = TZ_OF_STATE.get(code, ""), "from your state"
        std = now = ZONE_STD_OFFSET.get(zone, std)
    if own:
        how = "profile"
        z = next((z for z, rx in TZ_PATTERNS.items() if re.search(rx, own, re.I)), "")
        if z:
            zone, std, now = z, ZONE_STD_OFFSET[z], ZONE_STD_OFFSET[z]
    if f.kind in CHOICE_KINDS and f.options:
        if own:
            opt = best_option(f.options, own)
            if opt:
                return Answer(opt, "profile")
        hits = [o for o in f.options if zone and re.search(TZ_PATTERNS[zone], o, re.I)]
        if not hits:                                    # match by UTC offset: "(UTC-08:00) …"
            hits = [o for o in f.options if _offset_of(o) in (std, now) and not re.search(r"\bmexico|chihuahua|tijuana|baja|"
                                                                                       r"guadalajara|central america|saskatchewan", o, re.I)]
        if hits:                                        # prefer "(US & Canada)" / plain US names
            hits.sort(key=lambda o: (not re.search(r"\bus\b|u\.s\.|canada|america/|united states", o, re.I),
                                     bool(re.search(r"central america|mexico|arizona", o, re.I)), len(o)))
            return Answer(hits[0], "profile", f"{zone or 'UTC' + format(std, '+g')} time ({how})")
        neutral = next((o for o in f.options if re.search(r"coordinated universal|^\(?(utc|gmt)\)?\s*$|\((utc|gmt)\)|"
                                                          r"(utc|gmt)\s*[+±]?\s*0?0(:00)?\b", o, re.I)), None) or \
            next((o for o in f.options if DECLINE.search(o) or re.search(r"\bother\b|not applicable|n/a|none", o, re.I)), None)
        if neutral:
            return Answer(neutral, "default", "no matching time zone - neutral option")
        return None
    text = own or (f"{zone} Time" if zone else f"UTC{std:+g}")
    return Answer(text, "profile", how)


def best_option(options: list[str], wanted: Any) -> Optional[str]:
    """The option that best matches `wanted` (text / yes-no / bool), or None."""
    if wanted is None or not options:
        return None
    if isinstance(wanted, bool):
        wanted = "yes" if wanted else "no"
    w = _n(wanted)
    if not w:
        return None
    norm = {o: _n(o) for o in options}
    for o, n in norm.items():                         # exact
        if n == w:
            return o
    alt = US_STATES.get(w) or STATE_CODES.get(w)      # "MO" <-> "Missouri"
    if alt:
        for o, n in norm.items():
            if n == alt or re.fullmatch(rf"{re.escape(alt)}( \(?[a-z]{{2}}\)?)?|[a-z]{{2}} {re.escape(alt)}|{re.escape(alt)} [a-z ]+", n):
                return o
    if YES.match(w) or NO.match(w):                   # yes / no style answers
        want_yes = bool(YES.match(w)) and not NO.match(w)
        hits = [o for o, n in norm.items() if (YES.match(n) if want_yes else NO.match(n))]
        if hits:
            return min(hits, key=len)
    if DECLINE.search(w):
        hits = [o for o in options if DECLINE.search(o)]
        if hits:
            return hits[0]
    if re.fullmatch(r"(usa|us|u s a?|united states|united states of america|america)", w):
        for want in ("united states of america", "united states", "usa", "us"):
            hit = next((o for o, n in norm.items() if n == want or n.startswith(want + " ")
                        and not re.search(r"minor|outlying|virgin", n)), None)
            if hit:
                return hit
    hits = [o for o, n in norm.items() if n and (n in w or w in n) and min(len(n), len(w)) >= 2]
    if hits:                                          # one contains the other: the closest one wins
        return min(hits, key=lambda o: (not (norm[o].startswith(w) or w.startswith(norm[o])),
                                        abs(len(norm[o]) - len(w))))
    wt = set(w.split())                               # word overlap
    best, score = None, 0.0
    for o, n in norm.items():
        ot = set(n.split())
        if not ot:
            continue
        s = len(wt & ot) / max(1, min(len(wt), len(ot)))
        if s > score:
            best, score = o, s
    if score >= 0.6:
        return best
    nums = re.findall(r"\d+", w)                      # numeric ranges: "8" -> "6-10 years"
    if nums:
        x = int(nums[0])
        for o in options:
            r = re.findall(r"\d+", o)
            if len(r) >= 2 and int(r[0]) <= x <= int(r[1]):
                return o
            if len(r) == 1 and re.search(r"\+|more|over|above", o, re.I) and x >= int(r[0]):
                return o
            if len(r) == 1 and re.search(r"less|under|below|fewer", o, re.I) and x < int(r[0]):
                return o
    return None


def decline_option(options: list[str]) -> Optional[str]:
    return next((o for o in options if DECLINE.search(o)), None)


# ---------------------------------------------------------------------------- profile rules
# (label pattern, how to get the value from the profile)
EEO = re.compile(r"\b(gender|sex\b|race|ethnic|hispanic|latin|veteran|disabilit|sexual orientation|"
                 r"transgender|lgbt)", re.I)
CONSENT = re.compile(r"\b(i agree|agree to|acknowledge|consent|privacy (policy|notice)|terms|certify|"
                     r"i confirm|i understand)", re.I)


SOURCE_RX = (r"how (did|do|have) you (first )?(hear|find|learn|come across|discover|get to know|find out|come to know|"
             r"become aware|get here|learn of)|"
             r"where (did|do|have) you (first )?(hear|find|see|learn|come across|discover)|"
             r"(hear|heard|learn(ed)?|find|found|know|knew|find out) (about|of) (us|this|the|our)\b|"
             r"(job|referral|application|candidate|lead|recruiting|recruitment|applicant|hire|hiring) source|^source\b|"
             r"source of (application|referral|hire|this)|how .{0,30}(found|heard of|learned of)|how were you referred|"
             r"what brought you|how .{0,20}(made|became) aware|^(referral|recruitment) channel")


def _rules():
    P = Profile
    return [
        # yes/no style questions first: their wording often contains "country", "phone", "state" ...
        (r"sponsor", lambda p: p.get("require sponsorship", "sponsorship", "visa sponsorship", "need sponsorship")),
        (r"authori[sz]ed to work|legally (authorized|eligible|able|permitted)|right to work|eligible to work|work permit",
         lambda p: p.get("authorized to work", "work authorization", "authorized", "eligible to work")),
        (r"previously (worked|been employed|employed)|former (employee|worker|contractor)|"
         r"(worked|been employed) (for|at|with) .{0,60}(before|previously|in the past)|current or former",
         lambda p: p.get("previously worked", "former employee") or "No"),
        (r"at least 18|18 years|over (the age of )?18|legal (working )?age", lambda p: p.get("over 18", "18+") or "Yes"),
        (r"relocat", lambda p: p.get("willing to relocate", "relocation")),
        (r"\bu\.?\s?s\.? person\b|united states person|us persons?\b.*(export|itar|ear)|export control|\bitar\b|"
         r"\b(are|is) you (a )?(u\.?s\.?|united states|american) citizen|citizen of the (u\.?s|united states)|"
         r"(u\.?s\.?|united states) citizen(ship)?\b|citizen or (lawful )?permanent resident|permanent resident",
         lambda p: "Yes" if p.us_citizen() else ""),
        (r"^(what is your )?(citizenship|citizenship status|country of citizenship|nationality)\b",
         lambda p: p.get("citizenship", "nationality") or ("U.S. Citizen" if p.us_citizen() else "")),
        (r"(currently )?(live|living|reside|residing|located|based) in the (u\.?s\.?a?|united states)|"
         r"(u\.?s\.?|united states) (resident|based)",
         lambda p: "Yes" if p.lives_in_us() else ""),
        (r"phone (device )?type|type of phone|device type", lambda p: p.get("phone type", "phone device type") or "Mobile"),
        (r"country phone code|phone country|country code|dialing code", lambda p: p.get("country")),
        (r"\bfirst\s*name|given name|preferred (first )?name", lambda p: p.first_name),
        (r"\blast\s*name|surname|family name", lambda p: p.last_name),
        (r"^(full |legal |your )?name\b|^name\s*\*?$", lambda p: p.full_name),
        (r"e-?mail", lambda p: p.get("email", "e mail")),
        (r"^(user ?name|login( id| name)?|user id)\b", lambda p: p.get("username", "user name") or p.get("email", "e mail")),
        (r"^(?!.*(extension|device|type|code)).*\b(phone|mobile|cell)", lambda p: p.get("phone", "mobile", "cell")),
        (r"linkedin", lambda p: p.get("linkedin")),
        (r"github", lambda p: p.get("github")),
        (r"website|portfolio|personal (site|url)|blog", lambda p: p.get("website", "portfolio")),
        (r"\b(zip|postal)\b", lambda p: p.address_parts()["zip"]),
        (r"address line ?2|^address 2|apartment|suite|\bunit\b", lambda p: p.address_parts()["line2"]),
        (r"street|address line ?1|^(home |street |mailing |current |residential )?address\s*\*?$|^address 1",
         lambda p: p.address_parts()["street"]),
        (r"^(?!.*location)(.*\b)?(city|town)\b", lambda p: p.address_parts()["city"]),
        (r"^\s*county\s*\*?$", lambda p: p.address_parts()["county"]),
        (r"^\s*(state|province|state ?/ ?province|state or province|region|state / region)\s*\*?$",
         lambda p: p.address_parts()["state"]),
        (r"^(today'?s )?date\s*\*?$|date signed|signature date|^date of (signature|today)|today'?s date",
         lambda p: time.strftime("%m/%d/%Y")),
        (r"^(your )?(full |legal )?(signature|signed name|electronic signature)\b", lambda p: p.full_name),
        (r"^\s*(current |home )?country( of residence| ?/ ?region| of citizenship)?\s*\*?$|^country\b",
         lambda p: p.get("country")),
        (r"location|where are you (based|located)|current(ly)? (live|reside)", lambda p: p.get("location", "city")),
        (r"current (company|employer)|present employer", lambda p: p.get("current company", "current employer", "company")),
        (r"current (job )?(title|role|position)", lambda p: p.get("current title", "title", "role")),
        (r"^(total )?years of (professional |relevant |work )?experience\b|how many years.*experience\s*\??$",
         lambda p: p.get("years of experience", "experience years")),
        (r"salary|compensation|pay (expectation|range)|desired pay", lambda p: p.get("salary expectation", "salary",
                                                                                     "desired salary", "compensation")),
        (r"start date|notice period|when can you start|earliest start|availability to start",
         lambda p: p.get("start date", "notice period", "availability")),
        (r"remote|hybrid|on-?site|in[- ]office|work arrangement", lambda p: p.get("work preference", "remote")),
        (r"pronoun", lambda p: p.get("pronouns")),
        (SOURCE_RX, lambda p: heard_source(p)),
        (r"gender|\bsex\b", lambda p: p.get("gender")),
        (r"hispanic|latin", lambda p: p.get("hispanic", "latino", "hispanic or latino")),
        (r"race|ethnic", lambda p: p.get("race", "ethnicity")),
        (r"veteran", lambda p: p.get("veteran", "veteran status")),
        (r"disabilit", lambda p: p.get("disability", "disability status")),
    ]


RULES = [(re.compile(rx, re.I), fn) for rx, fn in _rules()]


DEVICE = re.compile(r"phone (device )?type|type of phone|device type", re.I)
SOURCE = re.compile(SOURCE_RX, re.I)


def heard_source(profile: Profile) -> str:
    """profile.txt "Heard Source: …" (also "How did you hear: …"); LinkedIn when it is not there."""
    return (profile.get("heard source", "heard from", "how did you hear", "job source", "source") or "LinkedIn").strip()


def source_answer(f: "Field", profile: Profile) -> Optional["Answer"]:
    """How did you hear about / find this job: the profile's Heard Source (default LinkedIn); not in the
    list -> LinkedIn -> Other."""
    want = heard_source(profile)
    why = f"Heard Source: {want}" if want.lower() != "linkedin" else "LinkedIn, else Other"
    if f.kind in CHOICE_KINDS and f.options:
        multi = f.kind in ("checkbox_group", "listbox")
        opt = best_option(f.options, want) or next((o for o in f.options if re.search(r"linked ?in", o, re.I)), None)
        if not opt and not f.searchable:
            opt = next((o for o in f.options if re.match(r"^\s*other\b", o, re.I)), None) or \
                next((o for o in f.options if re.search(r"\bother\b", o, re.I)), None)
        if not opt and not f.searchable:               # neither LinkedIn nor Other: the closest kind of source
            for rx in (r"social|professional network", r"job (board|site|posting)|online|internet|web ?site|website",
                       r"career (site|page)|company (site|website)", r"search engine|google|indeed"):
                opt = next((o for o in f.options if re.search(rx, o, re.I)), None)
                if opt:
                    break
        if opt:
            return Answer([opt] if multi else opt, "profile", why)
    if f.kind in CHOICE_KINDS:                          # searchable / folders: the page tries in this order
        order = [want] + (["LinkedIn"] if want.lower() != "linkedin" else []) + ["Other"]
        return Answer(" || ".join(order), "profile", why)
    return Answer(want, "profile", why)


def device_type_option(options: list[str]) -> Optional[str]:
    """Phone device type: Mobile (or Cell), otherwise Work."""
    for rx in (r"\bmobile\b", r"\bcell", r"\bwork\b|business|office"):
        hit = next((o for o in options if re.search(rx, o, re.I)), None)
        if hit:
            return hit
    return None


def national_number(phone: str) -> str:
    """'+1 417 281 4480' -> '417 281 4480' (the country code goes into its own field)."""
    p = (phone or "").strip()
    m = re.match(r"^\+\s*(\d{1,3})[\s.\-]*(\(?\d.*)$", p)
    if m:
        cc, rest = m.group(1), m.group(2).strip()
        if cc == "1" or len(re.sub(r"\D", "", rest)) >= 7:
            return rest
    m = re.match(r"^00\s*\d{1,3}[\s.\-]+(\d.*)$", p)
    if m:
        return m.group(1).strip()
    digits = re.sub(r"\D", "", p)
    if len(digits) == 11 and digits.startswith("1") and not re.search(r"[\s().\-]", p):
        return digits[1:]
    return p


HISPANIC_Q = re.compile(r"hispanic|latin[oaxe]\b|latin[oa]\s*/\s*[oa]\b|latin@|latinx", re.I)
ETHNIC_Q = re.compile(r"ethnic|\brace\b|racial", re.I)
HISPANIC_OPT = re.compile(r"hispanic|latin", re.I)
NOT_HISPANIC = re.compile(r"\bnot\b|non[- ]?hispanic|neither|\bno\b", re.I)


def hispanic_answer(f: Field, label: str) -> Optional[Answer]:
    """"Are you Hispanic/Latino?" and ethnicity / race lists that offer it: always YES / Hispanic or Latino."""
    asks = bool(HISPANIC_Q.search(label))
    his = [o for o in (f.options or []) if HISPANIC_OPT.search(o) and not NOT_HISPANIC.search(o)]
    if not asks and not (ETHNIC_Q.search(label) and his):
        return None
    why = "Hispanic / Latino: Yes"
    multi = f.kind in ("checkbox_group", "listbox")
    if f.kind in CHOICE_KINDS and f.options:
        yes = [o for o in f.options if YES.match(_n(o))]
        opt = (yes[0] if asks and yes else None) or (his[0] if his else None)
        if opt:
            return Answer([opt] if multi else opt, "profile", why)
        return None
    if f.kind in CHOICE_KINDS and f.searchable:         # a search list: look for it
        return Answer(["Hispanic or Latino"] if multi else "Hispanic or Latino || Yes", "profile", why)
    if f.kind == "checkbox":                            # "Hispanic or Latino" as one tick box
        return Answer(True, "profile", why) if asks and not NOT_HISPANIC.search(label) else None
    if f.kind in ("text", "textarea"):
        return Answer("Yes" if asks else "Hispanic or Latino", "profile", why)
    return None


# "I confirm that I am authorized to work in the US", "I acknowledge …", "By checking this box I agree …",
# "Acknowledgement", "Please confirm …", "I certify / attest / understand / accept / consent / have read …"
ACK = re.compile(r"acknowledg|\bi (hereby )?(confirm|certify|attest|agree|consent|understand|accept|declare|affirm|"
                 r"acknowledge|authori[sz]e|have (read|reviewed))\b|^(please )?(confirm|certify|attest|affirm)\b|"
                 r"\bconfirmation\b|by (checking|clicking|selecting|ticking|submitting)|^(i )?agree\b|\bagree(ment)? to\b|"
                 r"\bterms (and|&) conditions\b|privacy (policy|notice|statement)|\bdeclaration\b|\bcertification\b|"
                 r"\battestation\b|\bconsent\b|read and (understood|understand|agree)", re.I)
# "confirm" boxes that ask for data, and opt-ins that are not acknowledgements
ACK_DATA = re.compile(r"e-?mail|password|phone|name\b|signature|initials|address|date|zip|postal|number|salary|city|"
                      r"\bstate\b|country|code\b|url|link|years?\b|\bwhich\b|\bwhat\b|\bwhen\b|\bwhere\b|\bhow\b", re.I)
ACK_OPTIN = re.compile(r"marketing|newsletter|promotional|job alerts?|talent (community|network|pool)|subscribe|"
                       r"future (job|opportunit|openings)|text messages?|\bsms\b|recruiting (emails|messages)", re.I)
ACK_YES = re.compile(r"^(yes|y|true|ok(ay)?|i (agree|acknowledge|confirm|accept|understand|certify|attest|consent|do|am|have)|"
                     r"agree(d)?|acknowledged?|confirm(ed)?|accept(ed)?|understood|certified|consent)\b", re.I)
ACK_NO = re.compile(r"\b(no|not|disagree|decline|don'?t|do not|refuse|reject)\b", re.I)


def ack_answer(f: Field, label: str) -> Optional[Answer]:
    """Acknowledgement / confirmation fields: tick the box, pick "Yes" / "I agree" / "I acknowledge", or type
    "Yes" - whatever the statement says (also "I confirm I will not need sponsorship")."""
    if not ACK.search(label) or ACK_OPTIN.search(label):
        return None
    why = "acknowledgement / confirmation"
    if f.kind == "checkbox":
        return Answer(True, "consent", why)
    multi = f.kind in ("checkbox_group", "listbox")
    if f.kind in CHOICE_KINDS and f.options:
        yes = [o for o in f.options if ACK_YES.match(_n(o)) and not ACK_NO.search(o)]
        if yes:
            return Answer([yes[0]] if multi else yes[0], "consent", why)
        if multi and len(f.options) == 1 and not ACK_NO.search(f.options[0]):   # one box with the statement itself
            return Answer([f.options[0]], "consent", why)
        return None
    if f.kind in CHOICE_KINDS and f.searchable:
        return Answer(["Yes"] if multi else "Yes || I agree || I acknowledge", "consent", why)
    if f.kind in ("text", "textarea") and not ACK_DATA.search(label):
        return Answer("Yes", "consent", why)
    return None


def fixed_answer(f: Field, profile: Profile) -> Optional[Answer]:
    """The answers that never change, whatever happened before: Hispanic / Latino -> Yes, acknowledgements /
    confirmations -> ticked / Yes, "How did you hear about us?" -> LinkedIn, else Other."""
    label = f.label.strip().rstrip("*").strip()
    a = hispanic_answer(f, label) or ack_answer(f, label)
    if a is None and SOURCE.search(label):
        a = source_answer(f, profile)
    return a


def fixed_preferences(f: Field, profile: Profile) -> list:
    """For a fixed-answer field the page did not take: the values to try, best first (never "Decline")."""
    label = f.label.strip().rstrip("*").strip()
    a = fixed_answer(f, profile)
    if a is None:
        return []
    multi = f.kind in ("checkbox_group", "listbox")
    wrap = (lambda o: [o]) if multi else (lambda o: o)
    if f.kind == "checkbox":
        return [True]
    if not f.options:
        return [a.value]
    first = a.value[0] if isinstance(a.value, list) and a.value else a.value
    order = [first] if isinstance(first, str) and first in f.options else []
    if SOURCE.search(label) and not hispanic_answer(f, label) and not ack_answer(f, label):
        want = heard_source(profile)
        for rx in (re.escape(want), r"linked ?in", r"^\s*other\b", r"\bother\b", r"social|professional network",
                   r"job (board|site|posting)|online|internet|web ?site|website"):
            order += [o for o in f.options if re.search(rx, o, re.I)]
    elif hispanic_answer(f, label):
        order += [o for o in f.options if YES.match(_n(o))] + \
                 [o for o in f.options if HISPANIC_OPT.search(o) and not NOT_HISPANIC.search(o)]
    else:
        order += [o for o in f.options if ACK_YES.match(_n(o)) and not ACK_NO.search(o)]
    seen, out = set(), []
    for o in order:
        if o not in seen:
            seen.add(o)
            out.append(wrap(o))
    return out


def answer_matches(current, want) -> bool:
    """Does the page already show this answer? ("LinkedIn || Other" = any of them; lists = same items)."""
    if isinstance(want, bool):
        return bool(current) is want if isinstance(current, bool) else str(current).lower() in (("true", "on", "yes")
                                                                                                  if want else ("false", "", "off"))
    if isinstance(want, list):
        cur = current if isinstance(current, list) else [current]
        return {_n(str(x)) for x in cur if x not in ("", None)} == {_n(str(x)) for x in want}
    cur = " ".join(current) if isinstance(current, list) else str(current or "")
    if not cur.strip():
        return False
    alts = [x.strip() for x in str(want).split("||") if x.strip()]
    return any(_n(x) == _n(cur) or (len(_n(x)) >= 3 and _n(x) in _n(cur)) for x in alts)


def answer_by_rules(f: Field, profile: Profile, eeo_decline: bool = True) -> Optional[Answer]:
    label = f.label.strip().rstrip("*").strip()
    his = hispanic_answer(f, label)
    if his is not None:
        return his
    ack = ack_answer(f, label)
    if ack is not None:
        return ack
    if SOURCE.search(label):
        return source_answer(f, profile)
    edu = education_answer(f, label, profile)
    if edu is not None:
        return edu
    if TIMEZONE.search(label):
        return timezone_answer(f, profile)
    if DEVICE.search(label) and f.options and not profile.get("phone type", "phone device type"):
        opt = device_type_option(f.options)
        if opt:
            return Answer(opt, "profile", "mobile, else work")
    for rx, fn in RULES:
        if not rx.search(label):
            continue
        try:
            raw = fn(profile)
        except Exception:  # noqa: BLE001
            raw = ""
        if not raw:
            continue                                    # maybe a later rule fits
        if f.kind == "select" and not f.options:         # dropdown read from the screen: type the value
            return Answer(raw, "profile")
        if f.kind in CHOICE_KINDS:
            opt = best_option(f.options, raw)
            if opt:
                return Answer([opt] if f.kind in ("checkbox_group", "listbox") else opt, "profile")
            if f.searchable:                            # Workday prompt / search lists: search for the value
                return Answer([raw] if f.kind == "listbox" else raw, "profile")
            continue                                # no option fits: another rule, else ChatGPT
        if f.kind == "checkbox":
            return Answer(bool(YES.match(_n(raw))), "profile")
        return Answer(raw, "profile")
    raw = profile.answer_for(label)                     # "Years of Python experience: 7" style facts
    if raw:
        if f.kind in CHOICE_KINDS and f.options:
            opt = best_option(f.options, raw)
            if opt:
                return Answer([opt] if f.kind in ("checkbox_group", "listbox") else opt, "profile")
        elif f.kind == "checkbox":
            return Answer(bool(YES.match(_n(raw))), "profile")
        else:
            return Answer(raw, "profile")
    if EEO.search(label) and eeo_decline and f.kind in CHOICE_KINDS:
        opt = decline_option(f.options)
        if opt:
            return Answer([opt] if f.kind in ("checkbox_group", "listbox") else opt, "decline",
                          "voluntary self-identification: declined")
    if f.kind == "checkbox" and f.required and CONSENT.search(label):
        return Answer(True, "consent", "required acknowledgement")
    yn = yes_no_default(f, label)
    if yn is not None:
        return yn
    return None


# ------------------------------------------------------------------------------- ChatGPT
OPEN_QUESTION = re.compile(r"\?\s*\*?$|^(why|what|how|describe|tell us|please (describe|explain|tell|share)|explain|"
                           r"share|in (a few|one|two) (words|sentences)|cover letter|summary|additional information|"
                           r"anything else|motivation|interest)", re.I)


# yes/no questions where "Yes" would hurt the application: these get "No"
NO_SAFE = re.compile(r"sponsor|visa|previously (worked|been employed|employed)|former (employee|worker)|"
                     r"(worked|been employed) (for|at|with) .{0,60}(before|previously|in the past)|"
                     r"relative|family member|related to (any|an?) (employee|member)|know anyone|friends? (who|that) work|"
                     r"non-?compete|restrictive (covenant|agreement)|non-?solicit|bound by|"
                     r"convict|criminal|felony|misdemeanou?r|pending charges|arrest|guilty|"
                     r"debarr|excluded|sanction|suspended|government (official|employee)|political(ly)? (exposed|position)|"
                     r"conflict of interest|terminated|fired|discharged|dismissed|asked to resign|disciplin|"
                     r"bankrupt|currently employed (by|at|with) (a )?(competitor|us|this company)|"
                     r"require (an )?accommodation|need (an )?accommodation|disabilit|veteran|"
                     r"(are|is) (you|there) .{0,30}(restriction|limitation)", re.I)
YN_TEXT = re.compile(r"^(are|do|does|did|will|would|can|could|have|has|is|were|was|should|may)\b.*\?\s*\*?$|"
                     r"\(\s*y(es)?\s*/\s*n(o)?\s*\)|yes\s*/\s*no|yes or no", re.I)


def yes_no_default(f: "Field", label: str) -> Optional["Answer"]:
    """A yes/no question the profile does not answer (radio, checkbox, list or text box): Yes -
    except where Yes would hurt (sponsorship, worked here before, relatives, non-compete, convictions …)."""
    if EEO.search(label):
        return None
    want = "No" if NO_SAFE.search(label) else "Yes"
    if f.kind in CHOICE_KINDS and f.options:
        has_yes = any(YES.match(_n(o)) for o in f.options)
        has_no = any(NO.match(_n(o)) for o in f.options)
        if not (has_yes and has_no) or len(f.options) > 4:
            return None
        opt = next((o for o in f.options if (YES if want == "Yes" else NO).match(_n(o))), None)
        if opt:
            return Answer([opt] if f.kind in ("checkbox_group", "listbox") else opt, "default", f"{want} (yes/no question)")
        return None
    if f.kind == "checkbox":                            # a lone box: tick it (unless ticking says "yes" to a bad thing)
        if SKIP_EMPTY.search(label):                    # "I currently work here" etc. are not yes/no questions
            return None
        if CONSENT.search(label) or YN_TEXT.search(label) or f.required or re.search(r"\byes\b|i (agree|confirm|certify|"
                                                                                       r"acknowledge|understand|accept)", label, re.I):
            return Answer(want == "Yes", "default", "ticked" if want == "Yes" else "left unticked")
        return None
    if f.kind in ("text", "textarea") and YN_TEXT.search(label.strip()) and not OPEN_QUESTION_WHY.search(label):
        return Answer(want, "default", f"{want} (yes/no question)")
    if f.kind == "select" and not f.options and YN_TEXT.search(label.strip()):
        return Answer(want, "default", f"{want} (yes/no question)")
    return None


OPEN_QUESTION_WHY = re.compile(r"^(why|what|how|describe|tell|explain|please (describe|explain|tell|share))\b", re.I)


def is_profile_question(label: str) -> bool:
    """Contact details, address, work authorization, EEO, consent ... - answered from the profile only."""
    lab = label.strip().rstrip("*").strip()
    return any(rx.search(lab) for rx, _ in RULES) or bool(EEO.search(lab)) or bool(CONSENT.search(lab)) or \
        bool(DEVICE.search(lab)) or bool(TIMEZONE.search(lab)) or bool(re.search(r"password", lab, re.I)) or \
        bool(re.search(r"^(school|university|college|degree|discipline|major|field of study|gpa)\b|graduation", lab, re.I))


# fields that must stay EMPTY when the profile has nothing for them (an invented value would be wrong)
SKIP_EMPTY = re.compile(r"middle (name|initial)|\bsuffix\b|\bprefix\b|extension|\bext\b|address line ?2|address 2|"
                        r"apartment|\bapt\b|suite|\bunit\b|preferred (first |last )?name|nick ?name|maiden|"
                        r"other (last )?names?|previous (last )?name|former name|\bfax\b|pager|secondary phone|"
                        r"alternate (phone|email)|second(ary)? (phone|email)|twitter|facebook|instagram|tiktok|"
                        r"referral (name|code|email)|referred by|referrer|employee (id|number)|coupon|promo|"
                        r"i currently work here|currently (work|employed) here|"   # set per job by the Work Experience routine
                        r"if (yes|so|other)|please specify|if applicable|other \(please", re.I)


def needs_chatgpt(f: Field) -> bool:
    """Questions the profile cannot answer - every one of them (optional ones too): open questions
    ("Why are you interested in this role?") and any other question the profile does not mention.
    Never: the candidate's own details (the profile is the only source) and fields that must stay empty."""
    if is_profile_question(f.label) or SKIP_EMPTY.search(f.label):
        return bool(f.error) and not is_profile_question(f.label)
    if f.kind in ("text", "textarea") and re.search(r"password", f.label, re.I):
        return False
    return True


def chatgpt_prompt(profile: Profile, fields: list[Field], job_text: str = "") -> str:
    qs = json.dumps([f.describe() for f in fields], ensure_ascii=False, indent=1)
    job = (job_text or "").strip()
    if len(job) > 6000:
        job = job[:6000] + " …"
    return (
        "You ARE the candidate below, filling in your own job application. Answer every question the way a "
        "confident, friendly professional would write it themselves.\n"
        "RULES:\n"
        "- Read the whole profile and ALL questions first, then answer each question.\n"
        "- Everything in the PROFILE is true. Citizenship, work authorization, location and experience in the "
        "profile decide the answer (a US citizen living in the US is a \"US person\", is authorized to work, "
        "needs no sponsorship).\n"
        "- Write like a human applicant, in the first person (I / my). NEVER mention the profile, a resume, "
        "missing information, an AI, verification, or that you cannot know/confirm something. Never write "
        "phrases like \"not provided\", \"not specified\", \"not mentioned\", \"I can't verify\", "
        "\"I don't have that information\", \"N/A\", \"as an AI\".\n"
        "- If the profile does not say it, give the natural answer a strong candidate with this background "
        "would give: a plausible specific number or range consistent with the profile's years of experience, "
        "\"Yes\" to willingness/ability questions, a short genuine sentence for open questions. Do not invent "
        "employers, degrees, certifications or licences.\n"
        "- For questions with \"options\", answer with option text copied EXACTLY from that list "
        "(type checkbox_group / listbox: a JSON list of options; radio / select: one option).\n"
        "- type \"checkbox\": answer true or false.\n"
        "- type \"select\" without options: answer with the exact value to choose (e.g. a country name).\n"
        "- Free-text questions: 1-4 natural sentences (max 120 words), specific, warm and professional; for "
        "motivation questions connect my real experience to this job and company. No bullet lists, no "
        "placeholders like [Company].\n"
        "- Voluntary demographic (EEO) questions: the profile's answer, otherwise the decline option.\n"
        "Return ONLY one JSON code block: {\"answers\": {\"<id>\": <answer>, ...}} with every id.\n\n"
        f"PROFILE:\n{profile.text.strip()}\n\n"
        + (f"JOB DESCRIPTION:\n{job}\n\n" if job else "")
        + f"QUESTIONS:\n{qs}\n"
    )


ROBOTIC = re.compile(r"not (been )?(provided|specified|mentioned|stated|available|included|listed|given)|"
                     r"(no|insufficient) (information|details|data)|(the|my|your) (profile|resume|cv) (does|did)n'?t|"
                     r"(profile|resume|cv) (does not|doesn't|did not) (say|mention|include|specify|state)|"
                     r"(can'?t|cannot|unable to|not able to) (verify|confirm|determine|know|provide|say|answer)|"
                     r"as an ai|language model|i (do not|don't) have (that|this|the|enough|access)|"
                     r"\bunknown\b|\bn/?a\b|to be (determined|confirmed)|\btbd\b|\[[a-z ]+\]|placeholder|"
                     r"based on (the|my) (profile|resume)|according to (the|my) (profile|resume)", re.I)


def robotic(answer: Any) -> bool:
    """An answer that does not sound like a person ("The detail was not provided in the profile", "I can't
    verify my exact number …", "N/A", "[Company]")."""
    if isinstance(answer, list):
        return any(robotic(a) for a in answer)
    return isinstance(answer, str) and bool(ROBOTIC.search(answer))


def parse_chatgpt_answers(obj: Any, fields: list[Field]) -> dict[int, Answer]:
    """Turn ChatGPT's {"answers": {...}} into validated answers (options snapped to the real ones)."""
    raw = obj.get("answers", obj) if isinstance(obj, dict) else {}
    by_id = {f.id: f for f in fields}
    out: dict[int, Answer] = {}
    for k, v in raw.items():
        try:
            fid = int(k)
        except (TypeError, ValueError):
            continue
        f = by_id.get(fid)
        if f is None or v in ("", None, []):
            continue
        if f.kind == "select" and not f.options:
            out[fid] = Answer(str(v[0] if isinstance(v, list) and v else v).strip(), "ChatGPT")
        elif f.kind in ("radio", "select"):
            opt = best_option(f.options, v[0] if isinstance(v, list) and v else v)
            if opt:
                out[fid] = Answer(opt, "ChatGPT")
        elif f.kind in ("checkbox_group", "listbox"):
            vals = v if isinstance(v, list) else [v]
            opts = [o for o in (best_option(f.options, x) for x in vals) if o]
            if opts:
                out[fid] = Answer(list(dict.fromkeys(opts)), "ChatGPT")
        elif f.kind == "checkbox":
            out[fid] = Answer(v if isinstance(v, bool) else bool(YES.match(_n(v))), "ChatGPT")
        else:
            out[fid] = Answer(str(v).strip(), "ChatGPT")
    return out


def needs_filling(f: Field) -> bool:
    """Skip fields the page already has a value for (e.g. pre-filled email)."""
    v = f.value
    if f.kind == "checkbox":
        return True
    if isinstance(v, list):
        return not v
    return not str(v or "").strip() or str(v).strip().lower() in ("select...", "select", "--", "please select",
                                                                   "choose...", "select an option")
