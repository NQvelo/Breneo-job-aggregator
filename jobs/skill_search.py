"""Exact catalog aliases, independent of the broader profile scoring groups."""
from functools import lru_cache
import re

from django.db.models import BooleanField, Func, Q

from .job_normalizer import get_skill_alias_index


@lru_cache(maxsize=1)
def _aliases():
    index = {alias.lower(): name.lower() for alias, name in get_skill_alias_index(unambiguous=True).items()}
    variants = {}
    for alias, name in index.items():
        variants.setdefault(name, {name}).add(alias)
    return index, variants


def skill_name(value):
    key = " ".join(value.lower().split())
    return _aliases()[0].get(key, key)


class HasSkill(Func):
    """Use bound values and a compiler-resolved column, including in subqueries."""
    output_field = BooleanField()

    def __init__(self, field, names):
        self.names = names
        super().__init__(field)

    def as_sql(self, compiler, connection, **extra_context):
        column, params = compiler.compile(self.source_expressions[0])
        if connection.vendor == "postgresql":
            rows = f"jsonb_array_elements_text({column}) AS skill(value)"
        else:
            rows = f"json_each({column}) AS skill"
        placeholders = ", ".join(["%s"] * len(self.names))
        sql = f"EXISTS (SELECT 1 FROM {rows} WHERE LOWER(TRIM(skill.value)) IN ({placeholders}))"
        return sql, [*params, *self.names]


def skill_q(value, *, required_only=False):
    key = skill_name(value)
    names = tuple(sorted(_aliases()[1].get(key, {key})))
    required = Q(HasSkill("skills_required", names))
    if required_only:
        return required
    return required | Q(HasSkill("skills_preferred", names)) | Q(HasSkill("tech_stack", names))


def text_term_q(value):
    if value.lower() in _aliases()[0]:
        # A complete technical term, including punctuation in C++, C# and .NET.
        title = Q(title__iregex=r"(^|[^\w+#])" + re.escape(value) + r"($|[^\w+#])")
    else:
        title = Q(title__icontains=value)
    return title | skill_q(value)
