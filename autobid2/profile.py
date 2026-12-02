"""profile.txt - the candidate facts used to fill application forms.

Free text. Lines of the form "Key: value" are picked up as facts (any order, any keys); the
whole text is also given to ChatGPT for questions that need judgment. Example:

    Name: Kevin Patrick Willet
    Email: kevin@example.com
    Phone: +1 555 010 0100
    Location: Austin, TX, United States
    LinkedIn: linkedin.com/in/kevinwillet
    Authorized to work in the US: Yes
    Require sponsorship: No
    Years of experience: 8
    Salary expectation: $160,000
    ...
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


def norm_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", key.lower()).strip()


@dataclass
class Profile:
    text: str
    path: str = ""
    facts: dict[str, str] = field(default_factory=dict)     # normalised key -> value

    def get(self, *keys: str) -> str:
        """First fact whose key equals, or contains, one of `keys` (normalised)."""
        for k in keys:
            nk = norm_key(k)
            if nk in self.facts:
                return self.facts[nk]
        for k in keys:
            nk = norm_key(k)
            for fk, v in self.facts.items():
                if re.search(rf"\b{re.escape(nk)}\b", fk):
                    return v
        return ""

    STOP = {"the", "a", "an", "of", "to", "in", "for", "you", "your", "do", "are", "is", "have", "how", "many",
            "what", "with", "and", "or", "on", "at", "by", "be", "will", "would", "can", "please", "if", "this"}

    def answer_for(self, question: str) -> str:
        """A fact whose key words all appear in the question - e.g. "Years of Python experience: 7"
        answers "How many years of Python experience do you have?". Longest key wins."""
        q = set(norm_key(question).split())
        best, size = "", 0
        for k, v in self.facts.items():
            words = [w for w in k.split() if w not in self.STOP]
            if len(words) >= 2 and all(w in q for w in words) and len(words) > size:
                best, size = v, len(words)
        return best

    # ---- citizenship -------------------------------------------------------------------------
    CITIZEN = re.compile(r"\b(u\.?\s?s\.?a?\.?|united states|american)\s+(citizen|national)\b|citizen of the (u\.?s|united states)|"
                         r"\bcitizenship\s*[:=-]?\s*(u\.?s\.?a?|united states|american)\b", re.I)

    def us_citizen(self) -> bool:
        """'Citizenship: US', 'US citizen: Yes', or "I am a US citizen" anywhere in profile.txt."""
        for k in ("us citizen", "u s citizen", "citizen", "american citizen"):
            v = self.facts.get(k, "")
            if v:
                return bool(re.match(r"\s*(yes|y|true)\b", v, re.I)) or bool(self.CITIZEN.search(f"{v} citizen"))
        c = self.get("citizenship", "nationality")
        if c:
            return bool(re.search(r"\b(u\.?s\.?a?|united states|american)\b", c, re.I))
        return bool(self.CITIZEN.search(self.text)) and not re.search(r"\bnot (a )?(u\.?s\.?|united states) citizen", self.text, re.I)

    def lives_in_us(self) -> bool:
        where = " ".join([self.get("country"), self.get("location"), self.address_parts().get("country") or "",
                          self.address_parts().get("state") or ""])
        if re.search(r"\b(usa|us|u\.s\.a?\.?|united states|america)\b", where, re.I):
            return True
        st = re.sub(r"[^a-z]", "", (self.address_parts().get("state") or "").lower())
        return len(st) == 2 and st.upper() in "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split() \
            or bool(re.search(r"\b(live|living|reside|residing|based) in the (us|u\.s\.|united states)\b", self.text, re.I))

    # ---- education / current job --------------------------------------------------------------
    def education(self) -> dict:
        """school / degree / major / gpa / start & end month+year - from separate lines (School:, Degree:,
        Major:, Graduation year:) or one line like "Education: B.S. Computer Science, University of Texas
        at Austin, 2012 - 2016"."""
        line = self.get("education")
        out = {"school": self.get("school", "university", "college"), "degree": self.get("degree"),
               "major": self.get("major", "field of study", "discipline", "area of study"), "gpa": self.get("gpa"),
               "start_year": "", "end_year": "", "start_month": 0, "end_month": 0}
        if line:
            if not out["school"]:
                m = re.search(r"([A-Z][\w.&' -]*(University|College|Institute|School|Academy)[\w.&' -]*|"
                              r"(University|College|Institute) of [\w.&' -]+)", line)
                if m:
                    out["school"] = m.group(0).strip(" ,-")
            if not out["degree"]:
                m = re.search(r"\b(Ph\.?D|M\.?B\.?A|M\.?S\.?c?|M\.?A|M\.?Eng|B\.?S\.?c?|B\.?A|B\.?Eng|B\.?Tech|"
                              r"Bachelor(?:'s)?(?: of [A-Z][a-z]+)?|Master(?:'s)?(?: of [A-Z][a-z]+)?|Associate(?:'s)?|"
                              r"Doctor(?:ate)?)\b\.?", line)
                if m:
                    out["degree"] = m.group(0)
            if not out["major"] and out["degree"]:
                m = re.search(re.escape(out["degree"]) + r"\s*(?:in|,|-)?\s*([A-Z][A-Za-z &/]+?)(?:,|\(| at | - |$)", line)
                if m and not re.search(r"University|College|Institute", m.group(1)):
                    out["major"] = m.group(1).strip()
        years = re.findall(r"\b(19[6-9]\d|20[0-4]\d)\b", " ".join([line, self.get("graduation year", "graduation date",
                                                                                     "graduated", "education years")]))
        if years:
            out["end_year"] = self.get("graduation year") and re.findall(r"\d{4}", self.get("graduation year"))[0] or years[-1]
            if len(years) >= 2:
                out["start_year"] = years[0]
        return out

    def current_job(self) -> dict:
        """start month / year of the current job ("Current job start: 06/2019" or "Start: June 2019")."""
        raw = self.get("current job start", "current start date", "employment start", "current role start", "job start")
        out = {"start_year": "", "start_month": 0, "end_year": "", "end_month": 0}
        y = re.search(r"\b(19|20)\d\d\b", raw or "")
        if y:
            out["start_year"] = y.group(0)
        m = re.search(r"\b(0?[1-9]|1[0-2])\s*/\s*(19|20)\d\d", raw or "")
        if m:
            out["start_month"] = int(m.group(1))
        else:
            for i, name in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")):
                if re.search(rf"\b{name}", raw or "", re.I):
                    out["start_month"] = i + 1
        return out

    # ---- address ------------------------------------------------------------------------------
    ADDRESS_KEYS = ("address line 1", "address 1", "street address", "street", "home address", "mailing address",
                    "current address", "residential address", "postal address", "address")

    def address_parts(self) -> dict:
        """street / city / state / zip / country from the profile - from separate lines, or split out of a
        one-line address like "123 Main St, Springfield, MO 65804, USA"."""
        street = ""
        for k in self.ADDRESS_KEYS:
            v = self.facts.get(norm_key(k), "")
            if v:
                street = v
                break
        if not street:                                  # "Home address (US): ..." but never "Email address"
            for fk, v in self.facts.items():
                if re.search(r"\b(address|street)\b", fk) and not re.search(r"e ?mail|web|ip|url|link", fk):
                    street = v
                    break
        out = {"street": street, "line2": self.get("address line 2", "address 2", "apartment", "apt", "suite", "unit"),
               "city": self.facts.get("city", ""), "state": self.get("state", "province", "region"),
               "zip": self.get("zip", "zip code", "postal code", "postcode"), "country": self.get("country"),
               "county": self.get("county")}
        parts = [p.strip() for p in street.split(",") if p.strip()]
        if len(parts) >= 2:                             # one-line address: split it
            out["street"] = parts[0]
            rest = parts[1:]
            if rest and re.search(r"^(usa|us|u\.s\.a?\.?|united states( of america)?|canada|uk|united kingdom)$", rest[-1], re.I):
                out["country"] = out["country"] or rest.pop()
            if rest:
                m = re.match(r"^([A-Za-z .]+?)\s+(\d{5}(?:-\d{4})?|[A-Z]\d[A-Z] ?\d[A-Z]\d)$", rest[-1])
                if m:
                    out["state"] = out["state"] or m.group(1).strip()
                    out["zip"] = out["zip"] or m.group(2)
                    rest.pop()
                elif re.fullmatch(r"\d{5}(-\d{4})?", rest[-1]):
                    out["zip"] = out["zip"] or rest.pop()
            if rest and re.search(r"\d", rest[0]) and len(rest) > 1:   # "Apt 4, City"
                out["line2"] = out["line2"] or rest.pop(0)
            if rest:
                out["city"] = out["city"] or rest[0]
        loc = [p.strip() for p in self.get("location").split(",") if p.strip()]
        if not out["city"] and loc:
            out["city"] = loc[0]
        if not out["state"] and len(loc) >= 2:
            out["state"] = loc[1]
        return out

    # ---- derived facts used by many forms --------------------------------------------------
    @property
    def full_name(self) -> str:
        return self.get("full name", "name", "candidate name") or \
            " ".join(x for x in (self.get("first name"), self.get("last name")) if x)

    @property
    def first_name(self) -> str:
        return self.get("first name", "given name") or (self.full_name.split()[0] if self.full_name else "")

    @property
    def last_name(self) -> str:
        return self.get("last name", "surname", "family name") or \
            (self.full_name.split()[-1] if len(self.full_name.split()) > 1 else "")


def parse_profile(text: str, path: str = "") -> Profile:
    facts: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip().lstrip("-*• ").strip()
        m = re.match(r"^([A-Za-z][^:]{0,60}?)\s*[:=]\s*(.+)$", line)
        if not m or m.group(1).lower().startswith(("http", "www")):
            continue
        key, value = norm_key(m.group(1)), m.group(2).strip()
        if key and value and key not in facts:
            facts[key] = value
    return Profile(text=text or "", path=path, facts=facts)


def load_profile(path: str) -> Profile:
    return parse_profile(Path(path).read_text(encoding="utf-8", errors="replace"), path)
