"""Единое слияние людей (BL-74, закрывает D28): поиск дублей, слияние карточек, импорт состава.

`merge_people(keep, drop)` переносит **все** обратные связи `Person` и `Athlete`, в том числе скрытые
(`related_name="+"`: `Membership.person`, `RepresentativeInvitation.person`). Каждая связь перечислена в
`PERSON_RULES` / `ATHLETE_RULES`; тест-инвентаризация (`people/tests/test_merge_inventory.py`) падает, если у новой
модели со ссылкой на человека или спортсмена нет правила.

Правила:

- `move` — перенести; конфликт уникальности — строка дубля удаляется (у `is_actual` сначала уходит в историю);
- `one` — связь один к одному: перенести, если у оставляемого нет своей, иначе удалить дубль;
- `m2m` — добавить оставляемого, убрать дубль;
- `member` — член семьи: в той же семье второй член не создаётся;
- `profile` — профиль в семье: в той же семье договоры и услуги профиля дубля переходят к профилю оставляемого;
- `period` — периоды в клубе: второй открытый период закрывается датой слияния;
- `redirect_source` — дубль уже был слит раньше: слияние запрещено;
- `athlete` — роль спортсмена: сливается отдельно (`ATHLETE_RULES`).

Дубль-человек остаётся скрытым (`PersonMergeRedirect`), его контакты очищаются, чтобы поиск не находил его.
Журнал — `PersonMergeLog` и `AuditLog` `person_merge` (только номера и числа). `dry_run` выполняет всё в
транзакции и откатывает её.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction
from django.utils import timezone

PERSON_FILL_FIELDS = (
    "middlename",
    "date_of_birth",
    "email",
    "phone",
    "telegram",
    "telegram_id",
    "photo",
    "comment",
    "gender",
)
ATHLETE_FILL_FIELDS = ("rank", "medical_certificate", "comment")
CLEARED_ON_DROP = ("telegram_id", "telegram", "phone", "email")

PERSON_RULES = {
    "school.athlete.person": "athlete",
    "school.coach.person": "one",
    "school.potentialclient.person": "one",
    "school.family.contact_person": "move",
    "school.familymember.person": "member",
    "organizations.membership.person": "move",
    "access.representativeinvitation.person": "move",
    "cabinet.datachangerequest.person": "move",
    "users.user.person": "move",
    "users.userpersonlink.suggested_person": "move",
    "bot.telegramparticipant.linked_person": "move",
    "members.personduplicateitem.person": "move",
    "members.personmergeredirect.source_person": "redirect_source",
    "members.personmergeredirect.target_person": "move",
    "members.personmergelog.master_person": "move",
}
ATHLETE_RULES = {
    "school.group.athletes": "m2m",
    "school.classenrollment.athlete": "move",
    "school.campenrollment.athlete": "move",
    "school.competitionentry.athlete": "move",
    "school.athletedocument.athlete": "move",
    "school.clubmembership.athlete": "period",
    "school.familyathleteprofile.athlete": "profile",
    "school.athleteexternallink.athlete": "move",
    "school.athleteexternallinkrejection.athlete": "move",
    "cabinet.documentsubmission.athlete": "move",
    "cabinet.datachangerequest.athlete": "move",
    "results.resultentry.athlete": "move",
    "users.userathletelink.athlete": "move",
}


class MergeError(ValueError):
    pass


class _DryRun(Exception):
    pass


@dataclass
class MergeReport:
    keep_id: int
    drop_id: int
    moved: Counter = field(default_factory=Counter)
    dropped: Counter = field(default_factory=Counter)
    dry_run: bool = False
    keep_athlete_id: int | None = None
    drop_athlete_id: int | None = None

    def as_dict(self) -> dict:
        return {
            "keep": self.keep_id,
            "drop": self.drop_id,
            "moved": dict(self.moved),
            "dropped": dict(self.dropped),
            "dry_run": self.dry_run,
        }


def relations_to(model) -> list:
    """Все связи на модель — прямые (FK/O2O/M2M с других моделей), включая скрытые `related_name="+"`."""
    return [
        f
        for f in model._meta.get_fields(include_hidden=True)
        if f.auto_created
        and not f.concrete
        and f.is_relation
        and f.related_model is not None
        and not f.related_model._meta.auto_created  # промежуточные таблицы M2M — через саму M2M-связь
    ]


def relation_key(rel) -> str:
    return f"{rel.related_model._meta.label_lower}.{rel.field.name}"


def _rule(rules: dict, rel) -> str:
    key = relation_key(rel)
    if key not in rules:
        raise MergeError(f"Нет правила слияния для связи {key} — добавьте его в people.merge")
    return rules[key]


def _move_row(obj, fk_name: str, target, report: MergeReport, key: str) -> None:
    setattr(obj, fk_name, target)
    try:
        with transaction.atomic():
            obj.save(update_fields=[fk_name])
        report.moved[key] += 1
        return
    except IntegrityError:
        pass
    if getattr(obj, "is_actual", False):
        obj.is_actual = False
        try:
            with transaction.atomic():
                obj.save(update_fields=[fk_name, "is_actual"])
            report.moved[key] += 1
            report.dropped[f"{key}:to_history"] += 1
            return
        except IntegrityError:
            pass
    type(obj)._base_manager.filter(pk=obj.pk).delete()
    report.dropped[key] += 1


def _move_generic(model, keep, drop, report: MergeReport, rules: dict, handlers: dict) -> None:
    for rel in relations_to(model):
        key = relation_key(rel)
        rule = _rule(rules, rel)
        related, fk_name = rel.related_model, rel.field.name
        if rule in handlers:
            handlers[rule](rel, keep, drop, report)
        elif rule == "m2m":
            for obj in list(related._base_manager.filter(**{fk_name: drop})):
                manager = getattr(obj, fk_name)
                if manager.filter(pk=keep.pk).exists():
                    report.dropped[key] += 1
                else:
                    manager.add(keep)
                    report.moved[key] += 1
                manager.remove(drop)
        elif rule == "one":
            for obj in list(related._base_manager.filter(**{fk_name: drop})):
                if related._base_manager.filter(**{fk_name: keep}).exists():
                    related._base_manager.filter(pk=obj.pk).delete()
                    report.dropped[key] += 1
                else:
                    _move_row(obj, fk_name, keep, report, key)
        elif rule == "move":
            for obj in list(related._base_manager.filter(**{fk_name: drop})):
                _move_row(obj, fk_name, keep, report, key)
        else:
            raise MergeError(f"Неизвестное правило {rule} для {key}")


def _fill(target, source, names) -> list[str]:
    changed = []
    for name in names:
        current, value = getattr(target, name), getattr(source, name)
        empty_current = current in (None, "") or (hasattr(current, "name") and not current)
        empty_value = value in (None, "") or (hasattr(value, "name") and not value)
        if empty_current and not empty_value:
            setattr(target, name, value)
            changed.append(name)
    return changed


# --- особые правила ---------------------------------------------------------------------------------------------


def _members(rel, keep, drop, report):
    from school.models import FamilyMember

    key = relation_key(rel)
    keep_families = set(FamilyMember._base_manager.filter(person=keep).values_list("family_id", flat=True))
    for member in list(FamilyMember._base_manager.filter(person=drop)):
        if member.family_id in keep_families:
            FamilyMember._base_manager.filter(pk=member.pk).delete()
            report.dropped[key] += 1
        else:
            _move_row(member, "person", keep, report, key)
            keep_families.add(member.family_id)


def _profiles(rel, keep, drop, report):
    from school.models import FamilyAthleteProfile

    key = relation_key(rel)
    for profile in list(FamilyAthleteProfile._base_manager.filter(athlete=drop)):
        twin = FamilyAthleteProfile._base_manager.filter(athlete=keep, family_id=profile.family_id).first()
        if twin is None:
            _move_row(profile, "athlete", keep, report, key)
            continue
        # тот же ребёнок в той же семье: договоры и услуги — к оставляемому профилю, дубль профиля удаляется
        _move_generic(FamilyAthleteProfile, twin, profile, report, _ALL_MOVE, {})
        FamilyAthleteProfile._base_manager.filter(pk=profile.pk).delete()
        report.dropped[key] += 1


class _AllMove(dict):
    def __contains__(self, key):
        return True

    def __getitem__(self, key):
        return "move"


_ALL_MOVE = _AllMove()


def _periods(rel, keep, drop, report):
    from school.models import ClubMembership

    key = relation_key(rel)
    open_q = {"season_to": "", "date_to__isnull": True}
    keep_open = ClubMembership._base_manager.filter(athlete=keep, **open_q).first()
    drop_open = ClubMembership._base_manager.filter(athlete=drop, **open_q).first()
    if keep_open and drop_open:
        # два открытых периода: остаётся ранний, второй закрывается датой слияния
        def start(m):
            return (m.date_from or timezone.localdate(), m.created_at)

        later = max(keep_open, drop_open, key=start)
        today = timezone.localdate()
        date_to = max(today, later.date_from) if later.date_from else today
        ClubMembership._base_manager.filter(pk=later.pk).update(date_to=date_to)
        report.dropped[f"{key}:closed_on_merge"] += 1
    for membership in list(ClubMembership._base_manager.filter(athlete=drop)):
        _move_row(membership, "athlete", keep, report, key)


def _redirect_source(rel, keep, drop, report):
    from members.models import PersonMergeRedirect

    if PersonMergeRedirect._base_manager.filter(source_person=drop, is_active=True).exists():
        raise MergeError("Этот человек уже слит с другим — выберите оставшуюся карточку")
    if PersonMergeRedirect._base_manager.filter(source_person=keep, is_active=True).exists():
        raise MergeError("Оставляемый человек уже слит с другим — выберите оставшуюся карточку")


def _athlete_role(rel, keep, drop, report):
    """Роль спортсмена: обе карточки — слить связи спортсмена; только у дубля — перенести на оставляемого."""
    from school.models import Athlete

    drop_athlete = Athlete._base_manager.filter(person=drop).first()
    if drop_athlete is None:
        return
    keep_athlete = Athlete._base_manager.filter(person=keep).first()
    report.drop_athlete_id = drop_athlete.pk
    if keep_athlete is None:
        _move_row(drop_athlete, "person", keep, report, relation_key(rel))
        report.keep_athlete_id = drop_athlete.pk
        return
    report.keep_athlete_id = keep_athlete.pk
    keep_athlete = Athlete._base_manager.select_for_update().get(pk=keep_athlete.pk)
    drop_athlete = Athlete._base_manager.select_for_update().get(pk=drop_athlete.pk)
    _move_generic(Athlete, keep_athlete, drop_athlete, report, ATHLETE_RULES, ATHLETE_HANDLERS)
    fields = _fill(keep_athlete, drop_athlete, ATHLETE_FILL_FIELDS)
    if keep_athlete.first_season in ("", "unknown") and drop_athlete.first_season not in ("", "unknown"):
        keep_athlete.first_season = drop_athlete.first_season
        fields.append("first_season")
    if fields:
        keep_athlete.save(update_fields=fields)
    Athlete._base_manager.filter(pk=drop_athlete.pk).delete()
    report.dropped["school.athlete"] += 1


PERSON_HANDLERS = {"member": _members, "redirect_source": _redirect_source, "athlete": _athlete_role}
ATHLETE_HANDLERS = {"profile": _profiles, "period": _periods}


# --- слияние ----------------------------------------------------------------------------------------------------


def contact_conflicts(a, b) -> list[str]:
    """Поля контактов, заполненные у обоих по-разному: такую пару автоматически не сливаем (BL-74)."""
    from people.normalize import normalize_phone

    conflicts = []
    if a.telegram_id and b.telegram_id and a.telegram_id != b.telegram_id:
        conflicts.append("telegram_id")
    if a.phone and b.phone and normalize_phone(a.phone) != normalize_phone(b.phone):
        conflicts.append("phone")
    if a.email and b.email and a.email.strip().lower() != b.email.strip().lower():
        conflicts.append("email")
    if a.gender and b.gender and a.gender != b.gender:
        conflicts.append("gender")
    return conflicts


def merge_people(
    keep,
    drop,
    *,
    actor=None,
    auto: bool = False,
    dry_run: bool = False,
    field_resolution: dict | None = None,
    cluster=None,
    job=None,
    note: str = "",
    write_log: bool = True,
) -> MergeReport:
    """Слить человека `drop` в `keep` со всеми связями. Необратимо: для проверки — `dry_run=True`."""
    if keep.pk == drop.pk:
        raise MergeError("Это один и тот же человек")
    if keep.organization_id != drop.organization_id:
        raise MergeError("Люди из разных организаций не сливаются")
    report = MergeReport(keep.pk, drop.pk, dry_run=dry_run)
    try:
        with transaction.atomic():
            _merge(keep, drop, report, actor, auto, field_resolution or {}, cluster, job, note, write_log)
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    return report


def _merge(keep, drop, report, actor, auto, field_resolution, cluster, job, note, write_log) -> None:
    from members.models import PersonMergeLog, PersonMergeRedirect
    from organizations.models import AuditLog
    from school import clubs
    from school.models import Athlete, Person

    keep = Person._base_manager.select_for_update().get(pk=keep.pk)
    drop = Person._base_manager.select_for_update().get(pk=drop.pk)
    _redirect_source(None, keep, drop, report)

    # поля: выбранные сотрудником, иначе пустые у оставляемого — из дубля
    chosen = []
    for name, person_id in field_resolution.items():
        if name in PERSON_FILL_FIELDS and int(person_id) == drop.pk and getattr(drop, name) not in (None, ""):
            setattr(keep, name, getattr(drop, name))
            chosen.append(name)
    fields = sorted({*chosen, *_fill(keep, drop, PERSON_FILL_FIELDS)})
    # уникальный Telegram ID: сначала снять у дубля, потом записать оставляемому
    Person._base_manager.filter(pk=drop.pk).update(**{name: None for name in CLEARED_ON_DROP})

    _move_generic(Person, keep, drop, report, PERSON_RULES, PERSON_HANDLERS)
    if fields:
        keep.save(update_fields=fields)

    Person._base_manager.filter(pk=drop.pk).update(is_external=False, club=None)
    PersonMergeRedirect._base_manager.update_or_create(
        source_person=drop,
        defaults={"target_person": keep, "job": job, "is_active": True, "organization_id": keep.organization_id},
    )
    athlete = Athlete._base_manager.filter(person=keep).first()
    if athlete is not None:
        clubs._sync_person_club(athlete)
    actor_obj = actor if getattr(actor, "pk", None) else None
    if write_log:
        PersonMergeLog._base_manager.create(
            organization_id=keep.organization_id,
            cluster=cluster,
            job=job,
            master_person=keep,
            merged_person_ids=[drop.pk],
            field_resolution=field_resolution,
            moved_relations=report.as_dict(),
            notes=note,
            created_by=actor_obj,
        )
    AuditLog.objects.create(
        organization_id=keep.organization_id,
        actor=actor_obj,
        action="person_merge",
        target_type="person",
        target_id=str(keep.pk),
        payload={**report.as_dict(), "auto": auto},
    )
