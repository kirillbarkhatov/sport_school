"""«Проверка загрузок» и «Доступ» в кабинете менеджера (BL-58, C4) — перенос /documents/review/ (BL-38) и
/access/ (BL-35, приглашения BL-36). Логика — прежние сервисы `cabinet.submissions` и `access.services`
(каждое действие пишет `AuditLog` там же); здесь — данные для экранов.
"""

from __future__ import annotations

from django.utils import timezone

from access import services as access_services
from access.views import STATUS_LABELS, build_rows, request_hints
from cabinet import submissions
from cabinet.models import PHOTO, DocumentSubmission, submission_label
from organizations.models import AuditLog
from school import document_status as ds
from school.models import AthleteDocument, DocumentType
from users.models import UserPersonLink, UserPersonLinkStatus

from .roster import status_text

ACCESS_ACTIONS = {
    "access_invitation_created": "Создано приглашение",
    "access_invitation_revoked": "Приглашение отменено",
    "access_invitation_accepted": "Приглашение принято",
    "access_request_linked": "Доступ выдан по заявке",
    "access_request_rejected": "Заявка отклонена",
    "access_request_postponed": "Заявка отложена",
    "access_revoked": "Доступ закрыт",
    "access_granted": "Доступ выдан",
    "access_representative_created": "Добавлен представитель",
    "access_telegram_id_set": "Записан Telegram ID",
    "access_family_created": "Создана семья",
}


def _person_name(person) -> str:
    return " ".join(x for x in (person.surname, person.name) if x) if person else ""


def _actor(user) -> str:
    return (user.get_full_name() or user.email or "") if user else ""


# --- Проверка загрузок -------------------------------------------------------------------------------------


def review(organization) -> dict:
    base = DocumentSubmission.objects.select_related("athlete__person", "submitted_by", "reviewed_by")
    pending = list(base.filter(status=DocumentSubmission.Status.PENDING).order_by("created_at"))
    current = {
        (link.athlete_id, link.doc_type): link
        for link in AthleteDocument.objects.filter(
            athlete_id__in={s.athlete_id for s in pending}, is_actual=True, doc_type__in=submissions.SUBMIT_TYPES
        )
    }
    today = timezone.localdate()
    return {
        "pending": [
            {
                "id": item.pk,
                "athlete_id": item.athlete_id,
                "athlete": _person_name(item.athlete.person),
                "doc_type": item.doc_type,
                "label": submission_label(item.doc_type),
                "dated": item.doc_type in ds.DATED,
                "photo": item.doc_type == PHOTO,
                "proposed_valid_until": item.proposed_valid_until,
                "submitted_by": _actor(item.submitted_by),
                "created_at": item.created_at,
                "current": ("фото в карточке есть" if item.athlete.person.photo else "фото нет")
                if item.doc_type == PHOTO
                else status_text(item.doc_type, current.get((item.athlete_id, item.doc_type)), today),
            }
            for item in pending
        ],
        "decided": [
            {
                "id": item.pk,
                "athlete": _person_name(item.athlete.person),
                "label": submission_label(item.doc_type),
                "status": item.status,
                "reason": item.reject_reason or "",
                "reviewed_at": item.reviewed_at,
                "reviewer": _actor(item.reviewed_by),
            }
            for item in base.exclude(status=DocumentSubmission.Status.PENDING).order_by("-reviewed_at")[:30]
        ],
        "types": [{"value": t, "label": DocumentType(t).label} for t in submissions.SUBMIT_TYPES],
        "reasons": [{"value": v, "label": label} for v, label in submissions.REJECT_REASONS],
    }


# --- Доступ представителей ---------------------------------------------------------------------------------


def access(organization, *, q: str = "", status: str = "") -> dict:
    status = status if status in STATUS_LABELS else ""
    rows = build_rows(organization, q=q, status=status)
    links = list(
        UserPersonLink.objects.filter(status=UserPersonLinkStatus.PENDING, user__is_staff=False)
        .exclude(user__is_superuser=True)
        .select_related("user", "suggested_person")
        .order_by("created_at")
    )
    postponed = access_services.postponed_until([link.user_id for link in links], organization)
    now = timezone.now()
    requests = []
    for link in links:
        user = link.user
        requests.append(
            {
                "user_id": user.pk,
                "name": user.get_full_name() or user.tg_first_name or "без имени",
                "tg_username": user.tg_username or "",
                "age_days": (now - link.created_at).days,
                "postponed": bool(postponed.get(user.pk)),
                "comment": getattr(link, "user_comment", "") or "",
                "suggested_person_id": link.suggested_person_id,
                "hints": [{"person_id": p.pk, "name": _person_name(p)} for p in request_hints(link)],
            }
        )
    requests.sort(key=lambda r: (r["postponed"], -r["age_days"]))
    families = []
    for row in rows:
        families.append(
            {
                "id": row.family.pk,
                "name": row.family.family_name or "",
                "athletes": [_person_name(a.person) for a in row.athletes],
                "representatives": [
                    {
                        "person_id": rep.member.person_id,
                        "name": _person_name(rep.member.person),
                        "relation": rep.member.get_relation_display(),
                        "status": rep.status,
                        "status_label": rep.status_label,
                        "invitation_id": rep.invitation.pk if rep.invitation else None,
                        "invitation_expires": rep.invitation.expires_at if rep.invitation else None,
                        "user_ids": [u.pk for u in rep.users],
                    }
                    for rep in row.representatives
                ],
            }
        )
    counts = {
        key: sum(1 for f in families for r in f["representatives"] if r["status"] == key) for key in STATUS_LABELS
    }
    journal = AuditLog.objects.filter(organization=organization, action__startswith="access_").select_related("actor")
    return {
        "requests": requests,
        "families": families,
        "statuses": [{"value": k, "label": v, "count": counts[k]} for k, v in STATUS_LABELS.items()],
        "journal": [
            {
                "at": e.created_at,
                "action": e.action,
                "text": ACCESS_ACTIONS.get(e.action, e.action),
                "actor": _actor(e.actor),
            }
            for e in journal.order_by("-created_at")[:30]
        ],
    }
