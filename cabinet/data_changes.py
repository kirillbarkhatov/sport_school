"""«Мои данные» в Кабинете и «Изменения данных» в /manage/ (BL-67).

Решение по умолчанию (концепция manager-cabinet-v2, «Открытые вопросы»): телефон и e-mail представитель меняет
сразу — изменение пишется в журнал карточки каждого его ребёнка; ФИО представителя и сведения о ребёнке (ФИО,
дата рождения) — предложением на проверку менеджеру. Принятое предложение меняет поля человека, решение уходит
сообщением в бот без персональных данных в тексте.
"""

from __future__ import annotations

import datetime as dt

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from access.services import audit
from school.models import Athlete, Person
from users.telegram_identity import normalize_phone

from .models import DataChangeRequest

SELF_FIELDS = ("surname", "name", "middlename")
CHILD_FIELDS = ("surname", "name", "middlename", "date_of_birth")
LABELS = {"surname": "Фамилия", "name": "Имя", "middlename": "Отчество", "date_of_birth": "Дата рождения"}
DAILY_LIMIT = 10  # предложений от одного пользователя в сутки
REJECT_REASONS = ["Не подтверждается документами", "Данные уже верны", "Нужен документ — загрузите в Кабинете"]


class DataChangeError(ValueError):
    pass


# --- Что видит представитель ---------------------------------------------------------------------------------


def _value(person: Person, field: str) -> str:
    value = getattr(person, field)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value or ""


def _request_payload(item: DataChangeRequest) -> dict:
    return {
        "id": item.id,
        "athlete_id": item.athlete_id,
        "changes": [
            {
                "field": field,
                "label": LABELS.get(field, field),
                "old": change.get("old", ""),
                "new": change.get("new", ""),
            }
            for field, change in item.changes.items()
        ],
        "comment": item.comment,
        "status": item.status,
        "reject_reason": item.reject_reason,
        "created_at": item.created_at,
    }


def my_data(person: Person, user, athlete_ids: list[int]) -> dict:
    athletes = Athlete.objects.select_related("person").filter(pk__in=athlete_ids).order_by("person__surname")
    requests = DataChangeRequest.objects.filter(submitted_by=user).order_by("-created_at")[:20]
    return {
        "self": {field: _value(person, field) for field in (*SELF_FIELDS, "phone", "email")},
        "children": [
            {"athlete_id": a.pk, **{field: _value(a.person, field) for field in CHILD_FIELDS}}
            for a in athletes
            if a.person_id != person.pk
        ],
        "requests": [_request_payload(item) for item in requests],
    }


# --- Телефон и e-mail — сразу ----------------------------------------------------------------------------------


def update_contacts(
    person: Person, *, actor, athlete_ids: list[int], organization, phone=None, email=None
) -> list[str]:
    """Телефон и e-mail меняются сразу. Значения в журнал не пишутся — только какие поля изменились."""
    changed = []
    if phone is not None:
        digits = normalize_phone(phone)
        if phone.strip() and len(digits) != 11:
            raise DataChangeError("Телефон — 11 цифр, например +7 900 000-00-00.")
        value = f"+{digits}" if digits else None
        if (person.phone or None) != value:
            person.phone = value
            changed.append("phone")
    if email is not None:
        value = email.strip().lower() or None
        if value:
            try:
                validate_email(value)
            except ValidationError as exc:
                raise DataChangeError("Неверный адрес e-mail.") from exc
        if (person.email or None) != value:
            person.email = value
            changed.append("email")
    if changed:
        with transaction.atomic():
            person.save(update_fields=changed)
            for athlete_id in athlete_ids:
                audit(
                    organization,
                    actor,
                    "cabinet_contacts_changed",
                    "person",
                    person.pk,
                    athlete=athlete_id,
                    fields=changed,
                )
    return changed


# --- Предложения на проверку -----------------------------------------------------------------------------------


def _clean(field: str, raw) -> str:
    value = " ".join(str(raw or "").split())
    if field == "date_of_birth":
        try:
            date = dt.date.fromisoformat(value)
        except ValueError as exc:
            raise DataChangeError("Дата рождения — в формате ГГГГ-ММ-ДД.") from exc
        if not dt.date(1900, 1, 1) <= date <= timezone.localdate():
            raise DataChangeError("Неверная дата рождения.")
        return value
    if field in ("surname", "name") and not value:
        raise DataChangeError(f"{LABELS[field]} не может быть пустым.")
    if len(value) > 100:
        raise DataChangeError(f"{LABELS[field]}: не длиннее 100 символов.")
    return value


def propose(
    person: Person, *, user, athlete: Athlete | None, values: dict, comment: str = "", organization
) -> DataChangeRequest:
    """Предложение исправить ФИО (или дату рождения ребёнка). Одно на человека: новое заменяет ждущее проверки."""
    target = athlete.person if athlete else person
    allowed = CHILD_FIELDS if athlete else SELF_FIELDS
    changes = {}
    for field in allowed:
        if field not in values:
            continue
        new = _clean(field, values[field])
        old = _value(target, field)
        if new != old:
            changes[field] = {"old": old, "new": new}
    comment = " ".join((comment or "").split())[:500]
    if not changes and not comment:
        raise DataChangeError("Измените хотя бы одно поле или опишите ошибку в комментарии.")
    since = timezone.now() - dt.timedelta(days=1)
    if DataChangeRequest.objects.filter(submitted_by=user, created_at__gte=since).count() >= DAILY_LIMIT:
        raise DataChangeError("Слишком много изменений за сутки — попробуйте завтра.")
    with transaction.atomic():
        pending = (
            DataChangeRequest.objects.select_for_update()
            .filter(person=target, status=DataChangeRequest.Status.PENDING)
            .first()
        )
        if pending:
            pending.changes, pending.comment, pending.submitted_by, pending.athlete = changes, comment, user, athlete
            pending.save(update_fields=["changes", "comment", "submitted_by", "athlete"])
            item = pending
        else:
            item = DataChangeRequest.objects.create(
                person=target, athlete=athlete, changes=changes, comment=comment, submitted_by=user
            )
        audit(
            organization,
            user,
            "data_change_proposed",
            "data_change",
            item.pk,
            **({"athlete": athlete.pk} if athlete else {}),
            fields=sorted(changes),
        )
    return item


# --- Проверка менеджером ---------------------------------------------------------------------------------------


def review(organization) -> dict:
    base = DataChangeRequest.objects.select_related("person", "athlete__person", "submitted_by").filter(
        organization=organization
    )
    pending = list(base.filter(status=DataChangeRequest.Status.PENDING).order_by("created_at"))
    decided = list(base.exclude(status=DataChangeRequest.Status.PENDING).order_by("-reviewed_at")[:30])

    def row(item: DataChangeRequest) -> dict:
        user = item.submitted_by
        person = item.person
        return {
            **_request_payload(item),
            "person_id": person.pk,
            "person": " ".join(x for x in (person.surname, person.name, person.middlename) if x),
            "subject": "спортсмен" if item.athlete_id else "представитель",
            "submitted_by": (user.get_full_name() or user.tg_username or f"пользователь {user.pk}") if user else "",
            "reviewed_at": item.reviewed_at,
        }

    return {"pending": [row(i) for i in pending], "decided": [row(i) for i in decided], "reasons": REJECT_REASONS}


def _decide(item_id: int, organization):
    item = (
        DataChangeRequest.objects.select_for_update()
        .select_related("person")
        .filter(pk=item_id, organization=organization)
        .first()
    )
    if item is None:
        raise DataChangeRequest.DoesNotExist
    if item.status != DataChangeRequest.Status.PENDING:
        raise DataChangeError("Решение уже принято.")
    return item


def accept(item_id: int, *, reviewer, organization) -> DataChangeRequest:
    with transaction.atomic():
        item = _decide(item_id, organization)
        person = Person.objects.select_for_update().get(pk=item.person_id)
        fields = []
        for field, change in item.changes.items():
            if field not in CHILD_FIELDS:
                continue
            new = change.get("new", "")
            setattr(
                person,
                field,
                dt.date.fromisoformat(new)
                if field == "date_of_birth"
                else (new or None if field == "middlename" else new),
            )
            fields.append(field)
        if fields:
            person.save(update_fields=fields)
        item.status, item.reviewed_by, item.reviewed_at = DataChangeRequest.Status.ACCEPTED, reviewer, timezone.now()
        item.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        audit(
            organization,
            reviewer,
            "data_change_accepted",
            "data_change",
            item.pk,
            **({"athlete": item.athlete_id} if item.athlete_id else {}),
            fields=sorted(fields),
        )
        _notify_on_commit(item)
    return item


def reject(item_id: int, *, reviewer, reason: str, organization) -> DataChangeRequest:
    reason = " ".join((reason or "").split())[:200]
    if not reason:
        raise DataChangeError("Укажите причину.")
    with transaction.atomic():
        item = _decide(item_id, organization)
        item.status, item.reject_reason = DataChangeRequest.Status.REJECTED, reason
        item.reviewed_by, item.reviewed_at = reviewer, timezone.now()
        item.save(update_fields=["status", "reject_reason", "reviewed_by", "reviewed_at"])
        audit(
            organization,
            reviewer,
            "data_change_rejected",
            "data_change",
            item.pk,
            **({"athlete": item.athlete_id} if item.athlete_id else {}),
        )
        _notify_on_commit(item)
    return item


def _notify_on_commit(item: DataChangeRequest) -> None:
    from .tasks import notify_data_change_decision

    organization_id = item.organization_id
    transaction.on_commit(lambda: notify_data_change_decision.delay(item.pk, organization_id=organization_id))


def decision_text(item: DataChangeRequest) -> str:
    """Без персональных данных: ни имён, ни значений — только итог и причина из списка или от менеджера."""
    if item.status == DataChangeRequest.Status.ACCEPTED:
        return "✅ Исправление данных в Кабинете принято."
    return (
        f"❌ Исправление данных в Кабинете не принято: {item.reject_reason}. Подробности — в Кабинете, «Мои данные»."
    )


def notifications_enabled() -> bool:
    return bool(settings.BOT_TOKEN) and not getattr(settings, "STAGING_MODE", False)
