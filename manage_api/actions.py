"""Действия кабинета менеджера (BL-58, C3): карточка спортсмена, документы, периоды в клубе, фото, уход и
возвращение в состав, объединение дублей. Каждое действие пишет `AuditLog`; правки полей возвращают прежние
значения — клиент отменяет правку обратной операцией через тот же API.

Файлы из хранилища здесь не удаляются (решения владельца нет): замена документа уводит прежний в историю,
удаление фото снимает его с карточки.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from access.services import audit
from people import services as people_services
from school import clubs, file_links, seasons
from school import document_status as ds
from school.document_ingest import DocumentIngestValidationError, ingest_single_document
from school.merge import MergeError, merge_athletes
from school.models import (
    Athlete,
    AthleteDocument,
    ClubMembership,
    Document,
    DocumentAIAnalysis,
    DocumentType,
    Group,
)

from . import files

ATHLETE_FIELDS = ("surname", "name", "middlename", "date_of_birth", "gender", "rank", "first_season", "group_ids")
DOCUMENT_FIELDS = ("valid_until", "issued_at", "comment", "paper_original")
PERIOD_FIELDS = ("club_id", "season_from", "season_to", "date_from", "date_to", "note")
GENDERS = ("male", "female")


class ActionError(ValueError):
    """Ошибка ввода: текст — для менеджера."""


class DuplicateError(ActionError):
    """BL-70: нашлись похожие люди — создать можно только явным «Это другой человек» (`force_new`)."""

    def __init__(self, message: str, candidates: list[dict]):
        super().__init__(message)
        self.candidates = candidates


def _actor_payload(athlete: Athlete, **extra) -> dict:
    return {"athlete": athlete.pk, **extra}


# --- Спортсмен --------------------------------------------------------------------------------------------


def _clean_athlete(data: dict, organization) -> dict:
    out = {}
    for name in ("surname", "name", "middlename"):
        if name in data:
            out[name] = (data[name] or "").strip()
    if "surname" in out and not out["surname"]:
        raise ActionError("Укажите фамилию.")
    if "name" in out and not out["name"]:
        raise ActionError("Укажите имя.")
    if "gender" in data:
        if data["gender"] not in GENDERS:
            raise ActionError("Укажите пол.")
        out["gender"] = data["gender"]
    if "date_of_birth" in data:
        born = data["date_of_birth"]
        if born and (born > timezone.localdate() or born.year < 1950):
            raise ActionError("Проверьте дату рождения.")
        out["date_of_birth"] = born
    if "rank" in data:
        rank = data["rank"] or ""
        if rank and rank not in dict(Athlete.RANK_CHOICES):
            raise ActionError("Неизвестный разряд.")
        out["rank"] = rank
    if "first_season" in data:
        value = data["first_season"] or "unknown"
        if value != "unknown" and seasons.parse(value) is None:
            raise ActionError("Неверный сезон.")
        out["first_season"] = value
    if "group_ids" in data:
        ids = sorted(set(data["group_ids"] or []))
        found = set(Group.objects.filter(pk__in=ids, organization=organization).values_list("pk", flat=True))
        if found != set(ids):
            raise ActionError("Группа не найдена.")
        out["group_ids"] = ids
    return out


def athlete_state(athlete: Athlete) -> dict:
    p = athlete.person
    return {
        "surname": p.surname or "",
        "name": p.name or "",
        "middlename": p.middlename or "",
        "date_of_birth": p.date_of_birth,
        "gender": p.gender or "",
        "rank": athlete.rank or "",
        "first_season": athlete.first_season or "unknown",
        "group_ids": sorted(athlete.groups_athletes.values_list("pk", flat=True)),
    }


def _apply(athlete: Athlete, values: dict) -> None:
    person = athlete.person
    person_fields = [n for n in ("surname", "name", "middlename", "date_of_birth", "gender") if n in values]
    for name in person_fields:
        setattr(person, name, values[name] or (None if name in ("middlename", "date_of_birth") else ""))
    if person_fields:
        person.save(update_fields=person_fields)
    athlete_fields = [n for n in ("rank", "first_season") if n in values]
    for name in athlete_fields:
        setattr(athlete, name, values[name] or (None if name == "rank" else "unknown"))
    if athlete_fields:
        athlete.save(update_fields=athlete_fields)
    if "group_ids" in values:
        athlete.groups_athletes.set(values["group_ids"])


@transaction.atomic
def create_athlete(data: dict, *, organization, actor) -> Athlete:
    values = _clean_athlete(data, organization)
    for required in ("surname", "name", "gender"):
        if not values.get(required):
            raise ActionError("Укажите фамилию, имя и пол.")
    if not values.get("date_of_birth"):
        raise ActionError("Укажите дату рождения — без неё не найти дубль и не связать с федерацией.")  # BL-71
    # BL-70: через сервис people. Точный дубль (ФИО + дата) — тот же человек; похожие — решение менеджера.
    result = people_services.find_or_create_person(
        organization,
        surname=values["surname"],
        name=values["name"],
        middlename=values.get("middlename") or None,
        born=values.get("date_of_birth"),
        gender=values["gender"],
        source="manage_create_athlete",
        actor=actor,
        force_new=bool(data.get("force_new")),
        force_reason="manager_confirmed_new",
    )
    if isinstance(result, people_services.PendingDecision):
        raise DuplicateError(
            "Похожий человек уже есть в базе. Откройте его карточку или подтвердите, что это другой человек.",
            [c.as_dict() for c in result.candidates],
        )
    person = result
    if hasattr(person, "athlete"):
        raise ActionError(f"Такой спортсмен уже есть — карточка #{person.athlete.pk}.")
    athlete = people_services.ensure_role(
        person,
        people_services.ATHLETE,
        rank=values.get("rank") or None,
        first_season=values.get("first_season") or "unknown",
    )
    if values.get("group_ids"):
        athlete.groups_athletes.set(values["group_ids"])
    club = clubs.organization_clubs(organization)
    clubs.open_period(athlete, club[0] if club else None, date_from=timezone.localdate(), actor=actor)
    external_id = data.get("external_athlete_id")
    if external_id:
        link_external(athlete, external_id, organization=organization, actor=actor)
    audit(organization, actor, "manage_athlete_create", "athlete", athlete.pk, external=bool(external_id))
    return athlete


def link_external(athlete: Athlete, external_id: int, *, organization, actor):
    """Связь карточки со спортсменом федерации (BL-64, решение владельца 3); повтор не дублирует, «Не он» снимается."""
    from federations import linking
    from federations.models import ExternalAthlete

    external = ExternalAthlete.objects.filter(pk=external_id).first()
    if external is None:
        raise ActionError("Спортсмен федерации не найден.")
    return linking.link(athlete, external, organization=organization, actor=actor)


def reject_external(athlete: Athlete, external_id: int, *, organization, actor) -> bool:
    """Снять связь или отклонить кандидата (BL-77): автосвязь эту пару больше не предложит."""
    from federations import linking
    from federations.models import ExternalAthlete

    external = ExternalAthlete.objects.filter(pk=external_id).first()
    if external is None:
        raise ActionError("Спортсмен федерации не найден.")
    return linking.reject(athlete, external, organization=organization, actor=actor)


@transaction.atomic
def update_athlete(athlete: Athlete, data: dict, *, organization, actor) -> dict:
    values = _clean_athlete(data, organization)
    before = athlete_state(athlete)
    changed = {k: v for k, v in values.items() if before.get(k) != v}
    if changed:
        _apply(athlete, changed)
        audit(organization, actor, "manage_athlete_update", "athlete", athlete.pk, fields=sorted(changed))
    return {k: before[k] for k in changed}


@transaction.atomic
def leave_club(athlete: Athlete, *, organization, actor) -> dict:
    """«Отметить уход из клуба»: открытый период закрывается сегодня, спортсмен убирается из групп; доступ
    представителей к Кабинету закрывается (правило BL-57). Возвращает данные для отмены."""
    membership = clubs.open_membership(athlete)
    if membership is None:
        raise ActionError("Спортсмен уже не в клубе.")
    group_ids = sorted(athlete.groups_athletes.values_list("pk", flat=True))
    clubs.close_period(membership, date_to=timezone.localdate(), actor=actor)
    athlete.groups_athletes.clear()
    audit(organization, actor, "manage_athlete_leave", "athlete", athlete.pk, groups=len(group_ids))
    return {"period_id": membership.pk, "group_ids": group_ids}


@transaction.atomic
def return_to_club(athlete: Athlete, *, organization, actor, period_id: int | None = None, group_ids=None) -> None:
    """Вернуть в состав: снова открыть указанный период (отмена ухода) или открыть новый с сегодняшнего дня."""
    if clubs.open_membership(athlete) is not None:
        raise ActionError("Спортсмен уже в клубе.")
    period = athlete.club_memberships.filter(pk=period_id).first() if period_id else None
    if period is not None:
        clubs.update_period(period, season_to="", date_to=None, actor=actor)
    else:
        club = clubs.organization_clubs(organization)
        clubs.open_period(athlete, club[0] if club else None, date_from=timezone.localdate(), actor=actor)
    if group_ids:
        values = _clean_athlete({"group_ids": group_ids}, organization)
        athlete.groups_athletes.add(*values["group_ids"])
    audit(organization, actor, "manage_athlete_return", "athlete", athlete.pk)


def merge(keep: Athlete, drop_id: int, *, organization, actor, dry_run: bool) -> dict:
    drop = Athlete.objects.filter(pk=drop_id, organization=organization).first()
    if drop is None:
        raise ActionError("Вторая карточка не найдена.")
    try:
        return merge_athletes(keep, drop, actor=actor, dry_run=dry_run).as_dict()
    except MergeError as exc:
        raise ActionError("Эти карточки объединить нельзя.") from exc


# --- Документы --------------------------------------------------------------------------------------------


def _date_or_none(value):
    return value or None


@transaction.atomic
def upload_document(athlete: Athlete, data: dict, uploaded, *, organization, actor) -> AthleteDocument:
    """Загрузить или заменить документ. Новый становится действующим, прежний действующий — в историю.
    Без файла — отметка «есть у клуба» (бумажный оригинал)."""
    doc_type = data.get("doc_type")
    if doc_type not in DocumentType.values:
        raise ActionError("Укажите тип документа.")
    paper = bool(data.get("paper_original"))
    if uploaded is None and not paper:
        raise ActionError("Приложите файл или отметьте «бумажный оригинал у клуба».")
    document = None
    if uploaded is not None:
        files.check_document(uploaded)
        uploaded = file_links.heic_to_jpeg(uploaded) or uploaded  # BL-63
        kind = files.check_document(uploaded)
        name = (getattr(uploaded, "name", "") or "document").rsplit("/", 1)[-1][:200]
        if name.rsplit(".", 1)[-1].lower() not in files.EXTENSIONS[kind]:
            name = f"{name}.{kind}"  # тип проверен по сигнатуре; имя — под него
        try:
            result = ingest_single_document(
                file_obj=uploaded,
                original_name=name,
                mime_type=files.MIME[kind],
                size=int(uploaded.size),
                uploaded_by=actor,
                source="manage",
                source_meta={"athlete_id": athlete.pk},
                enqueue_analysis=False,
                deduplicate=True,
                allowed_extensions=[e for exts in files.EXTENSIONS.values() for e in exts],
                max_size_mb=files.MAX_DOCUMENT_MB,
            )
        except DocumentIngestValidationError as exc:
            raise ActionError("Файл не подходит.") from exc
        document = Document.objects.get(pk=result.document_id)
        DocumentAIAnalysis.objects.get_or_create(
            document=document,
            defaults={"status": DocumentAIAnalysis.Status.SKIPPED, "error_message": "Загрузка менеджером: без AI"},
        )
    return attach_document(
        athlete, document, data, organization=organization, actor=actor, action="manage_document_upload"
    )


def attach_document(athlete: Athlete, document, data: dict, *, organization, actor, action: str) -> AthleteDocument:
    """Сделать документ действующим документом спортсмена; прежний действующий того же типа — в историю."""
    doc_type = data.get("doc_type")
    if doc_type not in DocumentType.values:
        raise ActionError("Укажите тип документа.")
    paper = bool(data.get("paper_original"))
    valid_until = _date_or_none(data.get("valid_until")) if doc_type in ds.DATED else None
    AthleteDocument.objects.filter(athlete=athlete, doc_type=doc_type, is_actual=True).update(is_actual=False)
    link = AthleteDocument.objects.filter(athlete=athlete, document=document).first() if document else None
    if link is None:
        link = AthleteDocument(athlete=athlete, document=document)
    link.doc_type = doc_type
    link.valid_until = valid_until
    link.issued_at = _date_or_none(data.get("issued_at"))
    link.comment = (data.get("comment") or "").strip()[:500]
    link.paper_original = paper
    link.is_actual = True
    link.needs_valid_until_clarification = False
    link.save()
    audit(
        organization,
        actor,
        action,
        "athlete_document",
        link.pk,
        **_actor_payload(athlete, doc_type=doc_type, file=document is not None),
    )
    return link


@transaction.atomic
def make_current(link: AthleteDocument, *, organization, actor) -> int | None:
    """«Сделать действующим» прежнюю версию (BL-62): поля документа не меняются, прежний действующий — в историю.

    Возвращает id прежнего действующего документа того же типа (для «Отменить») или None.
    """
    if link.doc_type == DocumentType.OTHER:
        raise ActionError("«Прочее» не бывает действующим.")
    if link.is_actual:
        raise ActionError("Документ уже действующий.")
    if link.doc_type in ds.DATED and link.valid_until and link.valid_until < timezone.localdate():
        raise ActionError("Срок документа истёк — загрузите новый или исправьте срок.")
    current = (
        AthleteDocument.objects.select_for_update()
        .filter(athlete_id=link.athlete_id, doc_type=link.doc_type, is_actual=True)
        .exclude(pk=link.pk)
    )
    previous = current.values_list("pk", flat=True).first()
    current.update(is_actual=False)
    link.is_actual = True
    link.save(update_fields=["is_actual"])
    audit(
        organization,
        actor,
        "manage_document_make_current",
        "athlete_document",
        link.pk,
        **_actor_payload(link.athlete, doc_type=link.doc_type, previous=previous),
    )
    return previous


def document_state(link: AthleteDocument) -> dict:
    return {name: getattr(link, name) for name in DOCUMENT_FIELDS}


@transaction.atomic
def update_document(link: AthleteDocument, data: dict, *, organization, actor) -> dict:
    before = document_state(link)
    values = {}
    for name in DOCUMENT_FIELDS:
        if name not in data:
            continue
        value = data[name]
        if name == "valid_until" and link.doc_type not in ds.DATED:
            value = None
        if name == "comment":
            value = (value or "").strip()[:500]
        if name == "paper_original":
            value = bool(value)
            if not value and link.document_id is None:
                raise ActionError("Без файла нужна отметка «бумажный оригинал у клуба».")
        values[name] = value
    changed = {k: v for k, v in values.items() if before[k] != v}
    if changed:
        for name, value in changed.items():
            setattr(link, name, value)
        fields = list(changed)
        if "valid_until" in changed:
            link.needs_valid_until_clarification = False
            fields.append("needs_valid_until_clarification")
        link.save(update_fields=fields)
        audit(
            organization,
            actor,
            "manage_document_update",
            "athlete_document",
            link.pk,
            **_actor_payload(link.athlete, fields=sorted(changed)),
        )
    return {k: before[k] for k in changed}


def document_link(link: AthleteDocument, *, organization, actor) -> str:
    if link.document_id is None:
        raise ActionError("Файла нет: оригинал у клуба.")
    audit(
        organization,
        actor,
        "manage_document_open",
        "athlete_document",
        link.pk,
        **_actor_payload(link.athlete, doc_type=link.doc_type),
    )
    return files.document_token(link.pk, actor.pk)


# --- Периоды в клубе --------------------------------------------------------------------------------------


def _clean_period(data: dict, organization) -> dict:
    out = {}
    if "club_id" in data:
        club_id = data["club_id"]
        if club_id is None:
            out["club"] = None
        else:
            from school.models import Club

            club = Club.objects.filter(pk=club_id).first()
            if club is None:
                raise ActionError("Клуб не найден.")
            out["club"] = club
    for name in ("season_from", "season_to"):
        if name in data:
            value = data[name] or ""
            if value and seasons.parse(value) is None:
                raise ActionError("Неверный сезон.")
            out[name] = value
    for name in ("date_from", "date_to", "note"):
        if name in data:
            out[name] = data[name] if name != "note" else (data[name] or "").strip()[:255]
    return out


def period_state(period: ClubMembership) -> dict:
    return {
        "club_id": period.club_id,
        "season_from": period.season_from,
        "season_to": period.season_to,
        "date_from": period.date_from,
        "date_to": period.date_to,
        "note": period.note,
    }


def _validation(exc) -> ActionError:
    from django.core.exceptions import ValidationError

    if isinstance(exc, ValidationError):
        messages = [m for ms in getattr(exc, "message_dict", {"": exc.messages}).values() for m in ms]
        return ActionError(" ".join(messages) or "Проверьте период.")
    return ActionError("Проверьте период: у спортсмена может быть только один открытый период.")


def add_period(athlete: Athlete, data: dict, *, organization, actor) -> ClubMembership:
    from django.core.exceptions import ValidationError
    from django.db import IntegrityError

    values = _clean_period(data, organization)
    try:
        with transaction.atomic():
            return clubs.add_period(athlete, values.pop("club", None), actor=actor, **values)
    except (ValidationError, IntegrityError) as exc:
        raise _validation(exc) from exc


def update_period(period: ClubMembership, data: dict, *, organization, actor) -> dict:
    from django.core.exceptions import ValidationError
    from django.db import IntegrityError

    before = period_state(period)
    values = _clean_period(data, organization)
    try:
        with transaction.atomic():
            clubs.update_period(period, actor=actor, **values)
    except (ValidationError, IntegrityError) as exc:
        raise _validation(exc) from exc
    return before


def delete_period(period: ClubMembership, *, organization, actor) -> dict:
    before = period_state(period)
    with transaction.atomic():
        clubs.delete_period(period, actor=actor)
    return before


# --- Фото -------------------------------------------------------------------------------------------------


@transaction.atomic
def set_photo(athlete: Athlete, uploaded, *, organization, actor) -> None:
    content = files.clean_photo(uploaded)
    person = athlete.person
    person.photo.save(content.name, content, save=False)
    person.save(update_fields=["photo"])
    audit(organization, actor, "manage_photo_upload", "athlete", athlete.pk)


@transaction.atomic
def delete_photo(athlete: Athlete, *, organization, actor) -> None:
    person = athlete.person
    if person.photo:
        person.photo = None
        person.save(update_fields=["photo"])
        audit(organization, actor, "manage_photo_delete", "athlete", athlete.pk)
