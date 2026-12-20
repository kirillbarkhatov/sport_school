"""BL-74: каждая связь на `Person` и `Athlete` (включая скрытые `related_name="+"`) перечислена в правилах
`people.merge` — новая модель без правила роняет тест."""

from django.apps import apps

from people.merge import ATHLETE_RULES, PERSON_RULES
from school.models import Athlete, Person


def _links_to(target) -> set[str]:
    found = set()
    for model in apps.get_models(include_auto_created=False):
        for f in model._meta.get_fields():
            if not f.auto_created and f.is_relation and f.related_model is target:
                found.add(f"{model._meta.label_lower}.{f.name}")
    return found


def test_every_link_to_person_has_merge_rule():
    missing = _links_to(Person) - set(PERSON_RULES)
    assert not missing, f"Нет правила слияния (people.merge.PERSON_RULES): {sorted(missing)}"


def test_every_link_to_athlete_has_merge_rule():
    missing = _links_to(Athlete) - set(ATHLETE_RULES)
    assert not missing, f"Нет правила слияния (people.merge.ATHLETE_RULES): {sorted(missing)}"


def test_rules_have_no_stale_entries():
    assert set(PERSON_RULES) - _links_to(Person) == set()
    assert set(ATHLETE_RULES) - _links_to(Athlete) == set()
