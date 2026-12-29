"""International imports fail closed. Local boards have their own category rules."""
import re

# A country-free location is necessary but not sufficient. In particular, "remote
# first", customers worldwide, distributed teams and generic "global" prose don't count.
_PLACELESS = frozenset("""
    remote remotely worldwide world wide global globally anywhere work working from home
    based location fully all the in any country countries time zones or and only
    flexible position role job friendly at
""".split())
_GLOBAL = re.compile(r"\b(world[ -]?wide|global(?:ly)?|anywhere|any country|all countries)\b", re.I)
_EXPLICIT = re.compile(
    r"\b(?:work(?:ing)? from anywhere(?: in the world)?|(?:hire|hiring|recruiting) (?:globally|worldwide)|"
    r"(?:position|role|job) (?:is )?(?:open|available) (?:from )?(?:anywhere|worldwide|globally)|"
    r"(?:applicants|candidates|applications) (?:from )?(?:anywhere|any country|all countries|worldwide)|"
    r"globally remote (?:role|position|job)|no (?:geographic|location) restrictions)\b", re.I,
)
_LOCK = re.compile(
    r"\b(?:must|should|need(?:s)? to|required to|have to) (?:currently )?(?:be )?"
    r"(?:(?:physically )?(?:based|located|living|resident|reside|live|work) (?:in|within|from)|"
    r"(?:legally )?(?:authori[sz]ed|eligible) to work|have (?:the )?right to work|be a citizen)\b"
    r"|\b(?:right|authori[sz]ation|permit|eligible) to work in\b"
    r"|\b(?:US[A]?|U\.S\.?|UK|EU|Europe|EMEA|LATAM|APAC|Americas|Canada|Australia|India|"
    r"United States|United Kingdom|North America)[ -](?:only|based|work authori[sz]ation)\b"
    r"|\b(?:only (?:open|available|hiring|considering)|restricted to|limited to candidates|"
    r"except for candidates|excluding|excluded countries|cannot hire|unable to (?:hire|employ)|"
    r"not (?:available|open) (?:in|to)|no visa sponsorship|residency required|"
    r"(?:open|available) (?:only )?to (?:residents|people living|those living)|"
    r"based in (?:the )?(?:US|EU|UK|EMEA|APAC|Americas|Europe|Canada|United States|Australia)|"
    r"(?:must|need to) (?:be )?(?:a )?(?:citizen|resident)|(?:residents?|citizens?) (?:of|only)|"
    r"(?:location|remote)[ :–-]+(?:the )?(?:US|USA|UK|EU|United States|EMEA|APAC|LATAM|Canada|Europe|India)|"
    r"(?:not|do not) (?:hire|accept applications|accept candidates) (?:in|from)|"
    r"(?:countries|regions) (?:where|in which) we (?:can )?(?:hire|employ)|"
    r"listed countries|following countries|similar regions|within (?:the )?(?:US|EU|UK|Europe)|"
    r"work from anywhere (?:in|within) (?!the world\b)|"
    r"(?:candidates?|applicants?) (?:based|located|residing) in|"
    r"(?:remote|hiring|open to (?:candidates|applicants)) (?:in|from|within) (?!anywhere|any country|all countries)|"
    r"(?:worldwide|globally|anywhere) (?:except|excluding|but)|"
    r"(?:required|mandatory) (?:time[ -]?zone|overlap|office attendance)|"
    r"overlap (?:with|of|at least)|(?:time[ -]?zones?|hours) (?:only|required|between)|"
    r"(?:US|European|Pacific|Eastern|Central|UK|CET|EST|PST) (?:business |working )?(?:hours|time[ -]?zones?)|"
    r"(?:(?:UTC|GMT)\s*[+-]\s*\d{1,2}|(?:PST|EST|CET|CEST|PDT|EDT) (?:time|overlap)|"
    r"\d+ hours? (?:of )?overlap)|hybrid (?:role|position|work|schedule)|on[ -]?site (?:role|position|work required))\b", re.I,
)
_OFFICE = re.compile(r"\b(?:hybrid|on[ -]?site|in[ -]?office|in[ -]?person)\b", re.I)
_GLOBAL_NAMES = {"worldwide", "world-wide", "global", "anywhere", "any country", "all countries"}
_ACCOUNT = re.compile(
    r"\b(?:sign[ -]?in|log[ -]?in|register|sign[ -]?up) (?:first |before |to |in order to )(?:you can )?apply"
    r"|\b(?:must|required to|need to|please) (?:register|sign[ -]?up|log[ -]?in|sign[ -]?in|create (?:an? )?(?:account|profile))"
    r"|\b(?:registration|login|account|sign[ -]?in) (?:is )?required\b"
    r"|\b(?:create|set up) (?:an? |your )?(?:candidate )?(?:account|profile) (?:on|with|at|in|for)\b"
    r"|\bcreate (?:an? )?(?:account|profile) (?:to|before)\b", re.I,
)
_BLOCKED = re.compile(r"we[\s._-]*work[\s._-]*remotely(?:\.com)?|wwr", re.I)
_FORM = re.compile(
    r"https://(?:(?:job-boards(?:\.eu)?|boards)\.greenhouse\.io/[\w-]+/jobs/\d+"
    r"|jobs(?:\.eu)?\.lever\.co/[\w-]+/[\w-]+/apply"
    r"|jobs\.ashbyhq\.com/[\w-]+/[\w-]+/application)/?", re.ASCII,
)


def blocked_source(job):
    raw = job.get("raw") or {}
    if not isinstance(raw, dict):
        raw = {}
    for name in (job.get("platform"), raw.get("source"), raw.get("platform"), job.get("source")):
        if _BLOCKED.fullmatch(str(name).strip()):
            return True
    for url in (job.get("apply_url"), job.get("url"), raw.get("url"), raw.get("source_url"),
                raw.get("apply_url"), raw.get("link"), job.get("external_job_id"), job.get("source_url"),
                job.get("applicationLink"), raw.get("applicationLink"), raw.get("applyUrl")):
        if "weworkremotely.com" in str(url).lower():
            return True
    return False


def _unrestricted(value):
    if not value:
        return True
    if isinstance(value, list):
        return all(_unrestricted(v) for v in value)
    if isinstance(value, dict):
        value = value.get("name") or value.get("addressCountry") or value.get("country")
    return isinstance(value, str) and value.lower().strip() in _GLOBAL_NAMES


def is_remote_worldwide_listing(job):
    raw = job.get("raw") or {}
    if not isinstance(raw, dict):
        return False
    loc = str(job.get("location") or "").strip()
    title = str(job.get("title") or "")
    desc = " ".join(str(job.get("description") or "").split())
    modes = [str(d.get(k) or "").lower() for d in (job, raw)
             for k in ("workplace_type", "workplaceType", "work_mode")]
    if (_OFFICE.search(" ".join([loc, title, *modes])) or raw.get("isRemote") is False
            or job.get("isRemote") is False or job.get("remote") is False):
        return False
    if any(token not in _PLACELESS for token in re.findall(r"[^\W_]+", loc.lower().replace("100%", ""))):
        return False
    for data in (job, raw):
        for key in ("location_country", "applicant_location_requirements", "location_requirements",
                    "applicantLocationRequirements", "locationRequirements", "locationRestrictions",
                    "candidate_required_location", "jobGeo", "secondaryLocations", "excludedCountries"):
            if not _unrestricted(data.get(key)):
                return False
        offsets = data.get("timezoneRestrictions")
        if offsets and (not isinstance(offsets, list) or not all(n in offsets for n in range(-11, 15))):
            return False
    if _LOCK.search(f"{title} {desc}") or re.search(r"\bremote\s*[-–(,:/]\s*(?!worldwide\b|global\b|anywhere\b)[a-z]", title, re.I):
        return False
    if re.search(r"\b(?:EMEA|LATAM|APAC|EU|USA|US|UK|Europe|Canada|Americas)\b", title):
        return False
    if _GLOBAL.search(loc):
        return True
    remote = "remote" in modes or re.search(r"\b(?:remote|home based|work from home)\b", f"{loc} {title}", re.I)
    return bool(remote and (_EXPLICIT.search(desc) or re.search(r"\b(?:remote worldwide|worldwide remote)\b", title, re.I)))


def direct_form_url(url):
    """Only exact HTTPS form paths, never arbitrary redirects, search or login links."""
    return isinstance(url, str) and bool(_FORM.fullmatch(url))


def is_international_listing_allowed(job):
    raw = job.get("raw") or {}
    if not isinstance(raw, dict) or blocked_source(job) or not is_remote_worldwide_listing(job):
        return False
    url = job.get("apply_url")
    if not direct_form_url(url) or raw.get("verified_form_url") != url:
        return False
    if raw.get("requires_registration") is not False or raw.get("direct_apply") is not True:
        return False
    if job.get("requires_registration") or job.get("direct_apply") is False:
        return False
    if _ACCOUNT.search(" ".join(str(job.get("description") or "").split())):
        return False
    return not re.search(r"\b(?:talent (?:pool|community|network)|open application|general application)\b",
                         str(job.get("title") or ""), re.I)
