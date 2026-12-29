"""Offline profession comparison using the bilingual onboarding catalog and job families."""

import re
from functools import lru_cache
from typing import NamedTuple

from interview_api.role_catalog import match_role_slug

from . import role_categories as roles


class Role(NamedTuple):
    family: str | None
    specialty: str | None = None


# Group the existing catalog IDs. A title in either language has the same specialty.
_FAMILIES = {
    roles.SOFTWARE_ENGINEERING: "react frontend backend fullstack mobile ios android web embedded game qa qa_auto eng_manager",
    roles.DEVOPS_CLOUD: "devops cloud sre sysadmin platform security network",
    roles.DATA_AI: "data_analyst data_engineer data_scientist ml ai bi",
    roles.DESIGN: "product_designer ux ui graphic motion",
    roles.PRODUCT_BUSINESS_ANALYSIS: "product_manager product_owner business_analyst product_ops",
    roles.PROJECT_PROGRAM_MANAGEMENT: "project_manager program_manager scrum pmo",
    roles.MARKETING: "digital_marketing performance content_marketing brand seo social",
    roles.SALES_SUCCESS: "account_executive sdr customer_success account_manager bdr success_associate",
    roles.FINANCE_ACCOUNTING: "accountant financial_analyst bookkeeper controller auditor",
    roles.HR_RECRUITING: "recruiter hr_generalist talent people_ops",
    roles.CUSTOMER_SUPPORT: "support_specialist support_lead technical_support",
    roles.OPERATIONS_ADMIN: "operations_manager office_manager executive_assistant admin",
    roles.HEALTHCARE: "nurse physician medical_assistant healthcare_admin pharmacist",
    roles.EDUCATION: "teacher tutor instructional academic",
    roles.ENGINEERING_TRADES: "mechanical electrical civil technician electrician",
    roles.WRITING_MEDIA: "content_writer copywriter journalist editor video",
    "Legal": "lawyer paralegal compliance legal_counsel",
    "Consulting": "consultant strategy management_consultant analyst",
}
_BY_SLUG = {slug: Role(family, slug) for family, slugs in _FAMILIES.items() for slug in slugs.split()}
_FAMILY_NAMES = {name.casefold(): name for name in _FAMILIES}
_BROAD_CATEGORIES = {
    "data": roles.DATA_AI, "product": roles.PRODUCT_BUSINESS_ANALYSIS, "design": roles.DESIGN,
}
_RELATED = (
    {"react", "frontend", "web", "fullstack"}, {"backend", "fullstack"}, {"mobile", "android", "ios"},
    {"qa", "qa_auto"}, {"devops", "sre", "platform", "cloud"}, {"ml", "ai", "data_scientist"},
    {"ui", "ux", "product_designer"}, {"product_manager", "product_owner"}, {"accountant", "bookkeeper"},
    {"support_specialist", "support_lead", "technical_support"}, {"recruiter", "talent"},
)
DISTANT_SPECIALTY_PERCENT = 25

# Never infer from one shared tool such as Git or Excel.
_SIGNALS = {
    "frontend": {"react", "vue", "angular", "html", "css", "svelte"},
    "backend": {"django", "flask", "spring", "node.js", "express", "rails", "laravel"},
    "mobile": {"swift", "kotlin", "react native", "flutter"},
    "devops": {"kubernetes", "terraform", "ansible", "devops", "gitops"},
    "data_analyst": {"tableau", "power bi", "looker", "data science"},
    "accountant": {"quickbooks", "gaap", "ifrs", "xero"},
    "ui": {"design", "ui", "framer"},
}


@lru_cache(maxsize=8192)
def resolve_role(title="", category="", family=""):
    title = " ".join((title or "").casefold().split())
    category = (category or "").casefold().strip()
    if title in _FAMILY_NAMES:
        return Role(_FAMILY_NAMES[title])
    # Prefer a named role to an incidental technology in "Data Engineer (Python)".
    head = re.split(r"\s*(?:\(|,|\|| — | - )", title, maxsplit=1)[0]
    slug = match_role_slug(head) or (match_role_slug(title) if head != title else None)
    if slug in _BY_SLUG:
        return _BY_SLUG[slug]
    # "Engineer" alone is ambiguous. The feed groups it with trades.
    generic = re.fullmatch(r"(?:(?:junior|senior|mid|lead|staff) )?engineer(?: [ivx]+)?", title)
    label = None if generic else (family or roles.search_role_family(title, None))
    specific = _BY_SLUG.get(category)
    if specific and (not label or label == specific.family):
        return specific
    return Role(label or _BROAD_CATEGORIES.get(category or title))


def profile_role(profession, skills):
    role = resolve_role(profession)
    if role.family:
        return role
    skills = set(skills)
    matches = {key for key, signals in _SIGNALS.items() if len(signals & skills) >= 2}
    if {"python", "django"} <= skills:
        matches.add("backend")
    if "javascript" in skills and {"react", "angular", "vue"} & skills:
        matches.add("frontend")
    if matches == {"backend", "frontend"}:
        return _BY_SLUG["fullstack"]
    if len(matches) == 1:
        return _BY_SLUG[matches.pop()]
    return Role(None)


def profession_percent(job, role, profession):
    title = getattr(job, "title", "") or ""
    if profession and profession.casefold() == " ".join(title.casefold().split()):
        return 100
    if not role.family:
        return None
    target = resolve_role(title, getattr(job, "role_category", ""), getattr(job, "role_family", ""))
    if not target.family:
        return None
    if target.family != role.family:
        return 0
    if not target.specialty or not role.specialty:
        return 75
    if target.specialty == role.specialty:
        return 100
    if any({target.specialty, role.specialty} <= group for group in _RELATED):
        return 75
    return DISTANT_SPECIALTY_PERCENT
