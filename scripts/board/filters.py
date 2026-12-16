"""Relevance filters: early-career SWE/AI/Data roles in the user's recruiting cycles.

The user graduates December 2027, so three cycles are in scope:
  Summer 2027 internships, Fall 2027 internships and co-ops, and new-grad
  full-time roles starting Spring 2028.
A posting that states no start date is kept as "unspecified" rather than
dropped; only a stated date outside those windows rejects it.

`classify` is the single source of truth: the scrapers, the stored-row retire
pass and the rendered board all call it, so they cannot disagree.

Two independent role guards, because no single source is trustworthy on its own.
Simplify carries a `category` field; LinkedIn carries nothing, so titles are
screened as well.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Source categories we accept. Both naming schemes appear in the same feed.
ALLOWED_CATEGORIES = {
    "software", "software engineering",
    "ai/ml/data", "data science, ai & machine learning",
}
# Present in the feeds but out of scope for these searches.
EXCLUDED_CATEGORIES = {"hardware", "hardware engineering", "product",
                       "product management", "quant", "quantitative finance"}

ROLE_WORDS = re.compile(
    r"\b(software|swe|developer|engineer|engineering|programmer|data|"
    r"machine learning|ml|ai|artificial intelligence|deep learning|nlp|"
    r"computer vision|backend|back-end|frontend|front-end|full[ -]?stack|"
    r"platform|infrastructure|devops|site reliability|sre|cloud|systems|"
    r"analytics|research|technology|technical|computer science|informatics|"
    r"information science|security|cyber\w*)\b",
    re.I,
)

# Unambiguous software signals. Narrower than ROLE_WORDS on purpose: this is
# the only thing allowed to overrule a category veto, so "Hardware Engineering"
# must not qualify while "Software Engineer" does.
STRONG_ROLE = re.compile(
    r"\b(software|swe|developer|programmer|full[ -]?stack|backend|back-end|"
    r"frontend|front-end|machine learning|data scien\w*|data engineer\w*|"
    r"artificial intelligence|computer science)\b",
    re.I,
)

# Feeds with no category (LinkedIn, company ATS boards, vansh) let "Engineering Intern" mean
# structural, mining or process work. For them the title must carry a software/data/AI signal.
TECH_TITLE = re.compile(
    r"\b(software|swe|sde|developer|programmer|programming|full[ -]?stack|back[ -]?end|front[ -]?end|"
    r"web|mobile|ios|android|machine learning|ml|ai|artificial intelligence|deep learning|nlp|llm|"
    r"gen ?ai|generative|computer vision|data|analytics|computer science|computer engineering|"
    r"cyber\w*|security engineer\w*|information security|application security|cloud|devops|"
    r"site reliability|sre|platform|infrastructure|quant\w*|algorithm\w*|embedded software|"
    r"firmware|robotics software|technology|informatics|database|tooling|forward deployed|"
    r"research scientist|automation engineer\w*|test automation|systems software|"
    r"network engineer\w*|it)\b",
    re.I,
)

# A posting must look like an internship.
INTERN_WORDS = re.compile(r"\b(interns?|internships?|co-?ops?|apprentice|trainee|summer analyst)\b", re.I)

# Hard excludes: seniority and non-engineering signals.
EXCLUDE_TITLE = re.compile(
    r"\b(senior|sr\.?|(?<!technical )staff|principal|lead|manager|director|head of|vp|"
    r"phd (only|required)|postdoc|faculty|professor|"
    r"sales|marketing|recruit|hr |human resources|finance intern|"
    r"accounting|legal|paralegal|nurse|teacher)\b",
    re.I,
)

# Roles that are technically internships but not the target discipline.
EXCLUDE_DISCIPLINE = re.compile(
    r"\b(mechanical|civil|chemical|biomedical|aerospace structures|"
    r"manufacturing|industrial|supply chain|logistics|hardware test|"
    r"validation technician|field service|quality technician|"
    r"revenue management|portfolio (resource|management)|procurement|"
    r"merchandising|clinical|regulatory|actuarial|audit|tax|"
    r"strategy & insights|brand|communications|public relations|structural|mining|mine|"
    r"fire protection|process engineer\w*|hvac|electrical engineer\w*|optical|aerodynamic\w*)\b",
    re.I,
)


# --- the user's "not interested" screen ------------------------------------------
# Applies to every source, curated ones included. Engineering roles that merely mention
# a product ("Product Engineer", "Software Engineer, Product") are not caught.
NOT_INTERESTED = re.compile(  # always out, even "Product Manager, Machine Learning"
    r"\b(product (manager|management|owner|analyst|marketing|design\w*|strategy|operations)|"
    r"apm|associate product manager|(technical )?program manag\w*)\b", re.I)
# Out unless the title also carries a clear software signal ("Financial Software Engineer").
BUSINESS = re.compile(
    r"\b(business (analyst|analysis|development|operations|strategy|systems analyst)|biz ?ops|"
    r"strategy|strategic|consult\w*|investment banking|banking analyst|finance|financial|"
    r"accounting|marketing|sales|operations analyst|go[- ]to[- ]market)\b", re.I)
NOT_INTERESTED_CATEGORIES = {"product", "product management"}
# Graduate-degree roles. A title that also names a bachelor's ("BS/MS") stays.
GRAD_DEGREE = re.compile(r"\b(ph\.? ?d\.?|doctoral|doctorate|masters?|master's|m\.s\.|ms|msc|mba|"
                         r"graduate students?|postgrad\w*)(?![\w'])", re.I)
BACHELORS = re.compile(r"\b(bs|b\.s\.|ba|b\.a\.|bachelor\w*|undergrad\w*)(?![\w'])", re.I)


def not_interested(job) -> bool:
    title = job.title or ""
    if NOT_INTERESTED.search(title):
        return True
    if BUSINESS.search(title) and not STRONG_ROLE.search(title):
        return True
    if (job.category or "").strip().lower() in NOT_INTERESTED_CATEGORIES:
        return True
    return bool(GRAD_DEGREE.search(title)) and not BACHELORS.search(title)


# --- Recruiting cycles --------------------------------------------------------

SUMMER_2027, FALL_2027, SPRING_2028 = "summer-2027", "fall-2027", "spring-2028"
UNSPECIFIED, OUT_OF_CYCLE = "unspecified", "other"
# Spring 2028 new grad is classified but switched off for now (2026-11-22): add it back
# here and FULLTIME to BoardConfig.kinds, and the new-grad feeds to the refresh scripts.
TARGET_CYCLES = (SUMMER_2027, FALL_2027)
CYCLE_LABEL = {
    SUMMER_2027: "Summer 2027",
    FALL_2027: "Fall 2027",
    SPRING_2028: "Spring 2028",
    UNSPECIFIED: "Start unspecified",
    OUT_OF_CYCLE: "Other cycle",
}
INTERN, COOP, FULLTIME = "intern", "coop", "fulltime"

COOP_WORD = re.compile(r"\bco-?ops?\b", re.I)
# Early-career full-time signals. A bare "Software Engineer" on a company board is
# usually an experienced hire, so full-time roles need one of these (or a new-grad feed).
EARLY_CAREER = re.compile(
    r"\b(new ?grad\w*|new college grad\w*|(university|college|recent) grad\w*|graduate|"
    r"early[- ]career|entry[- ]level|junior|jr\.?|class of 20\d\d|20\d\d start|rotational|"
    r"associate (software|data|ml|machine learning|ai|backend|frontend|full[ -]?stack|cloud|platform)|"
    r"(engineer|developer|scientist) (i|1)(?![\w.-]))", re.I)
# "Software Engineer II", "Data Scientist 3": past entry level.
LEVEL_UP = re.compile(r"\b(engineer|developer|scientist|analyst)\s+(ii|iii|iv|v|[2-9])\b", re.I)

# "Summer 2027" or "Summer '27"; never "Summer 12-week".
_SEASON = re.compile(r"\b(spring|summer|fall|autumn|winter)\s*(?:of\s*)?(?:20(\d\d)|'(\d\d))\b", re.I)
_MONTH = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|dec(?:ember)?)\.?\s*(20\d\d)\b", re.I)
_YEAR = re.compile(r"\b(20\d\d)\b")
_MONTH_SEASON = {"jan": "winter", "feb": "winter", "dec": "december"}


def _dates(texts: list[str]) -> tuple[set[tuple[str, int]], set[int]]:
    """(season, year) pairs and bare years stated anywhere in the texts."""
    seasons: set[tuple[str, int]] = set()
    years: set[int] = set()
    for text in texts:
        if not text:
            continue
        for season, yy, short in _SEASON.findall(text):
            seasons.add(("fall" if season.lower() == "autumn" else season.lower(), 2000 + int(yy or short)))
        for month, year in _MONTH.findall(text):
            seasons.add((_MONTH_SEASON[month[:3].lower()], int(year)))
        years.update(int(y) for y in _YEAR.findall(text))
    return seasons, years


def employment_kind(job) -> str | None:
    """intern, coop, fulltime (early career only), or None for an experienced hire."""
    title = job.title or ""
    if COOP_WORD.search(title):
        return COOP
    if INTERN_WORDS.search(title):
        return INTERN
    if EARLY_CAREER.search(title):
        return FULLTIME
    source = job.source or ""
    if source in NEW_GRAD_SOURCES:
        return FULLTIME
    if source in INTERN_SOURCES:
        return INTERN
    # ATS feeds put the employment type in `terms` ("Intern", "Internship").
    if any(INTERN_WORDS.search(t or "") for t in job.terms or []):
        return INTERN
    return None


def job_cycles(job, kind: str | None = None) -> list[str]:
    """Recruiting cycles a posting belongs to.

    [] or [UNSPECIFIED] style answers are deliberate: no stated start date means
    "unspecified", never "reject". OUT_OF_CYCLE means a stated date misses every window.
    """
    kind = kind or employment_kind(job)
    terms = [t for t in (job.terms or []) if t and t.strip().upper() != "N/A"]
    seasons, years = _dates(terms + [job.title or ""])
    if kind in (INTERN, COOP):
        hits = []
        if ("summer", 2027) in seasons:
            hits.append(SUMMER_2027)
        if ("fall", 2027) in seasons:
            hits.append(FALL_2027)
        if hits:
            return hits
        if seasons:
            return [OUT_OF_CYCLE]
        # A bare year with no season: 2027 could be either window; others cannot.
        if years and 2027 not in years:
            return [OUT_OF_CYCLE]
        return [UNSPECIFIED]
    if kind == FULLTIME:
        # Graduating Dec 2027: a December/Winter 2027 grad date or any 2028 start fits.
        if any(y == 2028 for _, y in seasons) or ("december", 2027) in seasons \
                or ("winter", 2027) in seasons or 2028 in years:
            return [SPRING_2028]
        if seasons or any(y < 2027 or y > 2028 for y in years):
            return [OUT_OF_CYCLE]  # e.g. "New Grad - Summer 2027" starts before graduation
        return [UNSPECIFIED]  # includes "2027 Start" and "Class of 2027": ambiguous, keep
    return [OUT_OF_CYCLE]


def classify(job) -> tuple[str | None, list[str]]:
    kind = employment_kind(job)
    return kind, job_cycles(job, kind)


@dataclass
class BoardConfig:
    """Tunable relevance rules. Kept as data so the CLI can override them."""

    # Cycles a posting may belong to. UNSPECIFIED keeps undated postings; an empty
    # set disables the cycle check (used by callers that judge only the role).
    cycles: set[str] = field(default_factory=lambda: {*TARGET_CYCLES, UNSPECIFIED})
    kinds: set[str] = field(default_factory=lambda: {INTERN, COOP})
    max_tier: int = 4
    allow_categories: set[str] = field(default_factory=lambda: set(ALLOWED_CATEGORIES))
    linkedin_pages: int = 0  # 0 = the mode's default page cap
    linkedin_mode: str = "deep"
    linkedin_queries: list | None = None
    max_age_days: int | None = 120

    def cycle_ok(self, job, kind: str | None = None) -> bool:
        if not self.cycles:
            return True
        return any(c in self.cycles for c in job_cycles(job, kind))


INTERN_SOURCES = {"simplify", "vansh", "speedyapply"}
NEW_GRAD_SOURCES = {"simplify_newgrad", "vansh_newgrad"}
# Trusted on discipline and location, still held to kind and cycle. The new-grad list is
# not: it is broad (consulting, hardware, every US city), so it gets the normal checks.
CURATED_SOURCES = {"simplify"}


def keep_job(job, cfg: BoardConfig) -> bool:
    """Decide whether a scraped posting belongs on the board."""
    title = job.title or ""
    category = (job.category or "").strip().lower()

    kind = employment_kind(job)
    if kind is None or kind not in cfg.kinds:
        return False
    if kind == FULLTIME and LEVEL_UP.search(title):
        return False
    if not cfg.cycle_ok(job, kind):
        return False
    if not_interested(job):
        return False

    # Simplify's internship repo is hand-curated: trust it on discipline and location.
    # It also lists some new-grad rows; those must still pass the seniority screen.
    if job.source in CURATED_SOURCES:
        return not (kind == FULLTIME and EXCLUDE_TITLE.search(title))

    if EXCLUDE_TITLE.search(title):
        return False
    if EXCLUDE_DISCIPLINE.search(title):
        return False
    # A category veto is overruled by an unambiguous software title. Sources
    # mis-file: REV Robotics posted a literal 'Software Engineer Intern' under
    # category 'hardware', and the veto used to discard it.
    if category and category in EXCLUDED_CATEGORIES and not STRONG_ROLE.search(title):
        return False

    # Discipline: an allowed category OR an engineering title admits the role.
    # Requiring both discarded real work - Simplify tagged Waymo's 'Scenes
    # Intern' as Software, and the title vocabulary threw it away. Feeds with no
    # category at all (LinkedIn) still depend on the title, as before.
    category_ok = bool(category) and category in cfg.allow_categories
    if not category_ok and not ROLE_WORDS.search(title):
        return False
    if not category and not TECH_TITLE.search(title):
        return False

    if job.tier > cfg.max_tier:
        return False
    return True
