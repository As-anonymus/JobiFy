"""Six yes/no questions nearly every Workday form asks, each time in other words.

The owner confirms the answer to a topic once; after that any wording of it is answered. Plain rules, no AI, and
on purpose narrow: a question that is not clearly one of these topics, or whose answer could differ for this job,
is asked as before. Used only when no saved answer matches the question itself."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answers import AnswerBank, Question, Resolved, norm
from .models import AnswerEntry, Job, TopicAnswer

TOPICS = {  # key → how it is shown to the owner
    "right_to_work": "Are you allowed to work in the job's country? (only for jobs in your own country)",
    "sponsorship": "Do you need visa sponsorship? (only for jobs in your own country)",
    "worked_here": "Have you worked for this company before? (checked against your saved work)",
    "relatives": "Do you have relatives working at this company?",
    "non_compete": "Are you bound by a non-compete or similar agreement?",
    "adult": "Are you at least 18?",
}
YES_NO = ("Yes", "No")


@dataclass(frozen=True)
class Topics:
    """The confirmed answers, and what they depend on for this job."""
    answers: dict[str, str] = field(default_factory=dict)
    company: str = ""
    place: str = ""
    country: str = ""  # the owner's own


def _own_country(session: Session) -> str:
    return (session.scalars(select(AnswerEntry.answer).where(AnswerEntry.label == "Country", AnswerEntry.answer != "")
                            .order_by(AnswerEntry.id)).first() or "").strip()


def load(session: Session, job: Job) -> Topics:
    return Topics(confirmed(session), job.company or "", job.location_text or "", _own_country(session))


def for_question(session: Session, q: Question) -> str | None:
    """The topic a plain Yes/No question belongs to, for the owner to confirm; None for anything else."""
    return topic_of(q.text, _own_country(session)) if q.kind == "choice" and {"yes", "no"} <= {norm(o) for o in q.options} else None


def confirmed(session: Session) -> dict[str, str]:
    return {t.topic: t.answer for t in session.scalars(select(TopicAnswer)) if t.topic in TOPICS}


def confirm(session: Session, topic: str, answer: str) -> None:
    """Save the owner's answer to a topic; "" forgets it (asked again). The caller commits."""
    answer = answer.strip().capitalize()
    if topic not in TOPICS or answer not in ("", *YES_NO):
        raise ValueError("Unknown topic or answer")
    row = session.get(TopicAnswer, topic)
    if not answer:
        if row is not None:
            session.delete(row)
    elif row is None:
        session.add(TopicAnswer(topic=topic, answer=answer))
    else:
        row.answer = answer
    session.flush()


# --- Which topic a question is about ---

# Enough countries to notice that a question or a job is about another one than the owner's.
_COUNTRIES = re.compile(r"\b(" + "|".join("""united states|usa|the us|u s|united kingdom|uk|u k|great britain|england|scotland|wales
europe|european union|eu|eea|united arab emirates|uae|dubai|abu dhabi|saudi arabia|hong kong|new zealand|south africa|sri lanka
south korea|korea|czech republic|costa rica|argentina|australia|austria|bangladesh|belgium|brazil|bulgaria|canada|chile|china
colombia|croatia|cyprus|czechia|denmark|egypt|estonia|finland|france|germany|ghana|greece|hungary|iceland|india|indonesia
ireland|israel|italy|japan|kenya|latvia|lithuania|luxembourg|malaysia|malta|mexico|morocco|nepal|netherlands|nigeria|norway
pakistan|peru|philippines|poland|portugal|qatar|romania|russia|serbia|singapore|slovakia|slovenia|spain|sweden|switzerland
taiwan|thailand|turkey|ukraine|uruguay|vietnam""".replace("\n", "|").split("|")) + r")\b")
_SAME_COUNTRY = {"usa": "united states", "the us": "united states", "u s": "united states", "us": "united states",
                 "united states of america": "united states", "uk": "united kingdom", "u k": "united kingdom",
                 "great britain": "united kingdom", "england": "united kingdom", "scotland": "united kingdom",
                 "wales": "united kingdom", "dubai": "united arab emirates", "abu dhabi": "united arab emirates",
                 "uae": "united arab emirates"}
# Workday often gives a city alone. Known here for India only; elsewhere the country itself must be named.
_CITIES = {"india": re.compile(r"\b(bengaluru|bangalore|mumbai|navi mumbai|thane|pune|chinchwad|hyderabad|secunderabad|chennai|delhi|noida"
                               r"|gurugram|gurgaon|kolkata|ahmedabad|gandhinagar|vadodara|jaipur|indore|bhopal|nagpur|nashik|kochi|cochin"
                               r"|thiruvananthapuram|trivandrum|coimbatore|mysuru|mysore|mangaluru|visakhapatnam|lucknow|chandigarh|mohali"
                               r"|bhubaneswar|maharashtra|karnataka|telangana|tamil nadu|haryana|gujarat|kerala)\b")}


def _country(name: str) -> str:
    n = norm(name)
    return _SAME_COUNTRY.get(n, n)


def _countries(t: str) -> set[str]:
    return {_country(c) for c in _COUNTRIES.findall(t)}


# Reversed or split meaning: the confirmed Yes/No would say the opposite, or only part of it.
_TWISTED = re.compile(r"\b(without|not|cannot|can t|don t|unable|except|unless|neither|nor|under 18|younger|willing to|agree to|if hired)\b")
_THIS_COMPANY = re.compile(r"\b(us|our|this (company|organi[sz]ation|employer|firm)|the company|with the organi[sz]ation)\b")
_RULES = (
    ("adult", re.compile(r"\b(at least 18|over 18|above 18|18 years (of age )?(or|and) (older|above|over)|18 or (older|over|above))\b"), None),
    ("non_compete", re.compile(r"\b(non ?compete|non ?competition|non ?solicit(ation)?|restrictive covenants?)\b"), None),
    ("sponsorship", re.compile(r"\bsponsorship\b"), re.compile(r"\b(reside|current(ly)? sponsored)\b")),
    ("right_to_work", re.compile(r"\b(authori[sz]ed|eligible|legal right|right|permitted|allowed) to (work|be employed)\b"),
     re.compile(r"\b(reside|live|sponsorship|requires?|needs?|visa|permit)\b")),
    ("relatives", re.compile(r"\b(relatives?|family members?|members of your (immediate )?family|related to)\b.*\b(work\w*|employ\w*)\b"),
     re.compile(r"\b(government|official|regulatory|public|customers?|clients?|vendors?|suppliers?|competitors?|board|close|personal"
                r"|friends?|associates?|how many|years?)\b")),
    ("worked_here", re.compile(r"\b(previously|ever|before|past|former(ly)?|prior|been)\b"),
     re.compile(r"\b(appl(y|ied)|interview\w*|offer|months?|years?|current\w*|government|public|auditors?|customers?|clients?|military"
                r"|dismissed|terminated|convicted|relatives?|family|with)\b")),
)
_WORKED = re.compile(r"\b(worked (for|at)|work for|employed (by|with|at)|employee of|an employee or)\b")
_WITH_US = re.compile(r"\bemployed with us\b")


def _asked(text: str) -> str | None:
    """The question itself: up to its question mark, without the notes after it. None when several are asked."""
    if text.count("?") > 1:
        return None
    head = text.split("?")[0] if "?" in text else re.split(r"(?<=[a-z])\.\s", text, maxsplit=1)[0]
    return norm(head.replace("’", "'"))


def topic_of(text: str, country: str = "") -> str | None:
    """The one topic this question is clearly about, or None. `country`: the owner's own; a question about work
    rights in another one has no topic."""
    t = _asked(text or "")
    if not t or _TWISTED.search(t):
        return None
    for key, pattern, never in _RULES:
        if not pattern.search(t):
            continue
        if key == "worked_here":
            if not _WORKED.search(t) or never.search(_WITH_US.sub("", t)):
                return None
        elif never is not None and never.search(t):
            return None
        if key in ("sponsorship", "right_to_work") and _countries(t) - {_country(country)}:
            return None
        return key
    return None


# --- The answer for this job ---

_GENERIC = frozenset("""the and of for in india global group tech technology technologies solutions services consulting systems software
labs international limited ltd pvt private inc llc llp corp corporation company co gmbh plc""".split())


def _name(company: str) -> list[str]:
    words = norm(company).split()
    return [w for w in words if w not in _GENERIC] or words


def _in_own_country(place: str, country: str) -> bool:
    own, p = _country(country), norm(place)
    named = _countries(p)
    if not own or named - {own}:
        return False
    return own in named or bool(own in _CITIES and _CITIES[own].search(p))


def _about_this_company(t: str, company: str) -> bool:
    """The question says "us" or "this company", or names the employer; not a third company."""
    if _THIS_COMPANY.search(t.replace("let us know", "")):
        return True
    words = t.split()
    return any(len(w) > 2 and w in words for w in _name(company))


def _worked_there(bank: AnswerBank, t: str, company: str) -> bool:
    """One of the owner's saved employers is this company, or is named in the question."""
    here = " ".join(_name(company))
    for w in bank.history.work:
        mine = " ".join(_name(w.company))
        if mine and (f" {mine} " in f" {t} " or fuzz.token_set_ratio(mine, here) >= 85):
            return True
    return False


def resolve(bank: AnswerBank, q: Question) -> Resolved | None:
    """The confirmed answer to the question's topic, when it surely holds for this job; None asks the owner."""
    topics = bank.topics
    if topics is None or q.kind != "choice":
        return None
    options = {norm(o): o for o in q.options}
    key = topic_of(q.text, topics.country) if {"yes", "no"} <= options.keys() else None
    answer = topics.answers.get(key) if key else None
    if answer is None:
        return None
    t = _asked(q.text)
    if key in ("right_to_work", "sponsorship") and not _countries(t) and not _in_own_country(topics.place, topics.country):
        return None
    if key in ("worked_here", "relatives") and not _about_this_company(t, topics.company):
        return None
    if key == "worked_here" and (not bank.history.work or _worked_there(bank, t, topics.company)):
        return None
    return Resolved(None, options[answer.lower()])
