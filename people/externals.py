"""«Внешние» персоны (BL-78, концепция person-identity, раздел 9).

`Person(is_external=True)` — спортсмены других клубов, попавшие в базу до решения владельца от 20.12 (из протоколов).
Новые не создаются: результаты федераций сопоставляются в слое федераций (`ExternalAthlete`, BL-76). Здесь — отчёт для
решения владельца: на кого ссылаются заявки, результаты трансляций, документы, группы, семьи, и найден ли такой
спортсмен федерации. Удаление — отдельным решением владельца (см. «Открытые решения»), здесь его нет.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from people.merge import relation_key, relations_to
from people.normalize import full_name_key, name_key

# Служебные связи — не «ссылки» на человека (журнал дублей, перенаправления)
IGNORED = {
    "members.personduplicateitem.person",
    "members.personmergelog.master_person",
    "members.personmergeredirect.target_person",
    "members.personmergeredirect.source_person",
}
NO_REFS, NO_REFS_FOUND, WITH_REFS = "no_refs", "no_refs_found", "with_refs"


@dataclass
class ExternalRow:
    person_id: int
    athlete_id: int | None
    refs: dict[str, int] = field(default_factory=dict)
    federation_ids: list[int] = field(default_factory=list)

    @property
    def group(self) -> str:
        if self.refs:
            return WITH_REFS
        return NO_REFS_FOUND if self.federation_ids else NO_REFS


def _refs(obj) -> dict[str, int]:
    out = {}
    for rel in relations_to(type(obj)):
        key = relation_key(rel)
        if key in IGNORED or rel.related_model.__name__ == "Athlete":
            continue
        count = rel.related_model._base_manager.filter(**{rel.field.name: obj}).count()
        if count:
            out[key] = count
    return out


def _federation_matches(person) -> list[int]:
    from federations.linking import _surname_regex
    from federations.models import ExternalAthlete

    year = person.date_of_birth.year if person.date_of_birth else None
    if not person.surname or not person.name or year is None:
        return []
    key = name_key(person.surname, person.name)
    rows = ExternalAthlete.objects.filter(full_name__iregex=_surname_regex(person.surname), birth_year=year)
    return sorted(pk for pk, full_name in rows.values_list("pk", "full_name") if full_name_key(full_name) == key)


def external_rows(organization) -> list[ExternalRow]:
    from school.models import Athlete, Person

    rows = []
    for person in Person.all_objects.filter(organization=organization, is_external=True).order_by("pk"):
        athlete = Athlete.all_objects.filter(person=person).first()
        refs = _refs(person)
        if athlete is not None:
            refs.update({f"athlete:{k}": v for k, v in _refs(athlete).items()})
        rows.append(
            ExternalRow(
                person_id=person.pk,
                athlete_id=athlete.pk if athlete else None,
                refs=refs,
                federation_ids=_federation_matches(person),
            )
        )
    return rows
