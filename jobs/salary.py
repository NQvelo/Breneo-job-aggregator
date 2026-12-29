"""Extract comparable advertised pay. Unspecified currency and period stay unknown."""
from decimal import Decimal, InvalidOperation
import re

_CURRENCIES = {
    "₾": "GEL", "ლარი": "GEL", "ლარ": "GEL", "ლ": "GEL", "gel": "GEL",
    "$": "USD", "us$": "USD", "usd": "USD", "დოლარი": "USD", "€": "EUR",
    "eur": "EUR", "ევრო": "EUR", "£": "GBP", "gbp": "GBP", "cad": "CAD",
    "aud": "AUD", "chf": "CHF", "inr": "INR", "pln": "PLN", "₹": "INR",
}
_CURRENCY = r"(?:US\$|[$₾€£₹]|\b(?:USD|EUR|GBP|GEL|CAD|AUD|CHF|INR|PLN)\b|ლარ(?:ი|იდან|ამდე)?|ლ\b|დოლარი|ევრო)"
_NUMBER = r"(?:\d{1,3}(?:[ ,.\u00a0]\d{3})+|\d+)(?:[.,]\d{1,2})?\s*[kK]?"
_AMOUNT = re.compile(rf"(?<![\w.])({_CURRENCY})?\s*({_NUMBER})\s*({_CURRENCY})?", re.I)
_PERIODS = {
    "hour": r"\b(?:hour(?:ly)?|hrs?)\b|საათ(?:ში|ობრივი)",
    "day": r"\b(?:daily|day)\b|დღეში|დღიური",
    "week": r"\bweek(?:ly)?\b|კვირაში|კვირეული",
    "month": r"\b(?:month(?:ly)?|mo|mth)\b|თვეში|თვიური|ყოველთვიური",
    "year": r"\b(?:annual(?:ly)?|annum|year(?:ly)?|yr|p\.a)\b|წლიური|წელიწადში",
}
_LABEL = re.compile(
    r"(?:ხელფასი|ხელფასო (?:რეინჯი|დიაპაზონი)|ანაზღაურება\b|salary(?: range)?|base pay|pay range|compensation)\s*[:–—-]?\s*"
    r"(?:(?:ფიქსირებული|ხელზე ასაღები)\s+)?([^\n;]{1,100})", re.I,
)


def period_of(text):
    return next((key for key, pattern in _PERIODS.items() if re.search(pattern, str(text), re.I)), None)


def _number(text):
    if text is None:
        return None
    value = re.sub(r"\s+", "", str(text)).lower()
    scale = 1000 if value.endswith("k") else 1
    value = re.sub(r"[.,](?=\d{3}(?:[.,]|$))", "", value.removesuffix("k")).replace(",", ".")
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,2})?", value):
        return None
    try:
        amount = Decimal(value) * scale
        return amount if 0 < amount < 10**12 else None
    except InvalidOperation:
        return None


def _currency(text):
    key = str(text or "").strip().lower()
    return "GEL" if key.startswith("ლარ") else _CURRENCIES.get(key)


def parse_salary(text, *, from_description=False):
    text = str(text or "").strip()
    if not text:
        return None
    text = re.split(r"\s*\+\s*(?=bonus|ბონუს|equity|commission)", text, maxsplit=1, flags=re.I)[0]
    matches = list(_AMOUNT.finditer(text))
    if not matches:
        return None
    first = matches[0]
    # Don't treat experience, schedules, bonuses, or example figures as base pay.
    prefix = text[:first.start()].strip().lower()
    if re.search(r"bonus|equity|commission|ბონუს|%|negotiable|შეთანხმებით", prefix):
        return None
    amounts = [first]
    if len(matches) > 1:
        second = matches[1]
        gap = text[first.end():second.start()].strip()
        if re.fullmatch(r"[-–—~]|to|დან|იდან|მდე", gap, re.I) or first[3] == "ლარიდან":
            amounts.append(second)
        elif not re.search(r"bonus|ბონუს|\+|equity|commission", gap, re.I):
            return None
    currencies = {_currency(v) for m in amounts for v in (m[1], m[3]) if v}
    if len(currencies) > 1 or (from_description and not currencies):
        return None
    currency = next(iter(currencies), None)
    lo = _number(first[2])
    hi = _number(amounts[-1][2])
    if lo is None or hi is None:
        return None
    if len(amounts) == 2:
        if amounts[1][2].strip().lower().endswith("k") and lo < 1000 and hi >= 1000:
            lo *= 1000
        if hi < lo:
            return None
    elif re.search(r"\b(?:up to|max(?:imum)?|under)\b|მდე", text, re.I):
        lo = None
    elif re.search(r"\b(?:from|min(?:imum)?|starting at|at least)\b|დან|\d\s*\+(?!\s*\w)", text, re.I):
        hi = None
    return lo, hi, currency, period_of(text)


def salary_fields(salary, raw, description):
    raw = raw if isinstance(raw, dict) else {}
    currency = _currency(raw.get("salary_currency") or raw.get("salaryCurrency") or raw.get("currency"))
    period = period_of(raw.get("salary_period") or raw.get("salaryPeriod"))
    if salary:
        values = parse_salary(salary)
    else:
        lo = _number(raw.get("salary_from") or raw.get("salaryMin") or raw.get("minSalary") or raw.get("salary_min"))
        hi = _number(raw.get("salary_to") or raw.get("salaryMax") or raw.get("maxSalary") or raw.get("salary_max"))
        values = None
        if lo or hi:
            if not lo or not hi or lo <= hi:
                values = (lo, hi, currency, period)
        elif isinstance(raw.get("salary"), str):
            values = parse_salary(raw["salary"])
        if not values:
            for match in _LABEL.finditer(description or ""):
                prefix = description[max(0, match.start() - 18):match.start()]
                unit = re.search(r"\b(monthly|annual|yearly|hourly|weekly|daily|თვიური|წლიური|საათობრივი|ყოველთვიური)\s*$", prefix, re.I)
                text = match[1]
                # A pay scale may put the second figure on the next line after a grade.
                grade = re.match(r"\s*\([IVX]+ დონე[^)]*\)\s*[-–]\s*(\d+\s*ლარი)", description[match.end():])
                if grade:
                    text += " - " + grade[1]
                values = parse_salary((unit[0] if unit else "") + text, from_description=True)
                if values:
                    break
    if not values:
        return None, None, None, None
    lo, hi, code, unit = values
    return lo, hi, code or currency, unit or period
