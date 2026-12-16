"""Реестр документов сезона (BL-40, экран А4): строка на спортсмена, сроки и наличие документов сезона.

Заменяет таблицу клуба «ФИО — дата рождения — справка до — страховка до — свидетельство — ОМС». Только зона
сотрудников (`staff.area`) и только спортсмены текущей организации. Выгрузка XLSX пишется в `AuditLog`
(в ней сроки медицинских справок). Файлы документов здесь не открываются — для этого карточка спортсмена.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from io import BytesIO

from django.db.models import Prefetch
from django.http import HttpResponse
from django.utils import timezone
from django.views.generic import TemplateView, View

from organizations.models import AuditLog
from organizations.scoping import scope_organization
from users.mixins import StaffAreaRequiredMixin

from . import document_status as ds
from .models import Athlete, DocumentType, Group

STATUS_LABELS = {
    ds.OK: "в порядке",
    ds.EXPIRING: "истекает",
    ds.EXPIRED: "истёк",
    ds.MISSING: "нет",
    ds.NO_DATE: "без срока",
}
FILTERS = [
    ("", "Все"),
    ("attention", "Требуют внимания"),
    (ds.EXPIRING, "Истекает в 30 дней"),
    (ds.EXPIRED, "Истёк"),
    (ds.MISSING, "Нет документа"),
    (ds.NO_DATE, "Срок не указан"),
]
CSS = {ds.OK: "success", ds.EXPIRING: "warning", ds.EXPIRED: "danger", ds.MISSING: "secondary", ds.NO_DATE: "info"}


@dataclass
class Criteria:
    group: int | None = None
    doc_type: str = ""
    status: str = ""
    q: str = ""

    @classmethod
    def from_query(cls, data) -> Criteria:
        group = data.get("group", "")
        doc_type = data.get("doc", "")
        status = data.get("status", "")
        return cls(
            group=int(group) if group.isdigit() else None,
            doc_type=doc_type if doc_type in ds.SEASON_DOCUMENTS else "",
            status=status if status in dict(FILTERS) else "",
            q=data.get("q", "").strip()[:100],
        )

    def matches(self, chips: list[dict]) -> bool:
        if not self.status:
            return True
        relevant = [c for c in chips if not self.doc_type or c["type"] == self.doc_type]
        if self.status == "attention":
            return any(c["status"] in ds.ATTENTION for c in relevant)
        return any(c["status"] == self.status for c in relevant)


def rows(criteria: Criteria, *, today: dt.date | None = None) -> list[dict]:
    today = today or timezone.localdate()
    athletes = Athlete.objects.select_related("person").prefetch_related(
        Prefetch("groups_athletes", queryset=Group.objects.order_by("name"))
    )
    if criteria.group:
        athletes = athletes.filter(groups_athletes__pk=criteria.group)
    if criteria.q:
        athletes = athletes.filter(person__surname__icontains=criteria.q)
    athletes = list(athletes.distinct().order_by("person__surname", "person__name", "pk"))
    documents = ds.actual_documents(a.pk for a in athletes)
    out = []
    for athlete in athletes:
        chips = ds.chips(athlete.pk, documents, today)
        if not criteria.matches(chips):
            continue
        for chip in chips:
            chip["css"] = CSS[chip["status"]]
            chip["status_label"] = STATUS_LABELS[chip["status"]]
        person = athlete.person
        out.append(
            {
                "athlete": athlete,
                "surname": person.surname or "",
                "name": person.name or "",
                "middlename": person.middlename or "",
                "date_of_birth": person.date_of_birth,
                "groups": [g.name for g in athlete.groups_athletes.all()],
                "documents": chips,
            }
        )
    return out


def summary(items: list[dict]) -> list[dict]:
    """По каждому типу: сколько в порядке, истекает, истёк, нет — для шапки реестра."""
    out = []
    for doc_type in ds.SEASON_DOCUMENTS:
        counts = dict.fromkeys(ds.STATUSES, 0)
        for row in items:
            for chip in row["documents"]:
                if chip["type"] == doc_type:
                    counts[chip["status"]] += 1
        out.append({"label": DocumentType(doc_type).label, "counts": counts})
    return out


class SeasonRegistryView(StaffAreaRequiredMixin, TemplateView):
    template_name = "school/season_registry.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        criteria = Criteria.from_query(self.request.GET)
        items = rows(criteria)
        context.update(
            criteria=criteria,
            rows=items,
            summary=summary(items),
            groups=Group.objects.order_by("name"),
            doc_types=[(t, DocumentType(t).label) for t in ds.SEASON_DOCUMENTS],
            filters=FILTERS,
            status_labels=STATUS_LABELS,
            expiring_days=ds.EXPIRING_DAYS,
        )
        return context


class SeasonRegistryExportView(StaffAreaRequiredMixin, View):
    def get(self, request):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        criteria = Criteria.from_query(request.GET)
        items = rows(criteria)
        fills = {
            ds.EXPIRING: PatternFill("solid", fgColor="FFF3CD"),
            ds.EXPIRED: PatternFill("solid", fgColor="F8D7DA"),
            ds.MISSING: PatternFill("solid", fgColor="E2E3E5"),
            ds.NO_DATE: PatternFill("solid", fgColor="CFF4FC"),
        }
        wb = Workbook()
        ws = wb.active
        ws.title = "Документы сезона"
        header = ["Фамилия", "Имя", "Отчество", "Дата рождения", "Группы"]
        header += [DocumentType(t).label for t in ds.SEASON_DOCUMENTS]
        ws.append(header)
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in items:
            values = [
                row["surname"],
                row["name"],
                row["middlename"],
                row["date_of_birth"],
                ", ".join(row["groups"]),
            ]
            for chip in row["documents"]:
                if chip["valid_until"]:
                    values.append(chip["valid_until"])
                elif chip["status"] == ds.OK:
                    values.append("есть")
                else:
                    values.append(STATUS_LABELS[chip["status"]])
            ws.append(values)
            line = ws.max_row
            ws.cell(line, 4).number_format = "DD.MM.YYYY"
            for offset, chip in enumerate(row["documents"]):
                cell = ws.cell(line, 6 + offset)
                if chip["valid_until"]:
                    cell.number_format = "DD.MM.YYYY"
                if chip["status"] in fills:
                    cell.fill = fills[chip["status"]]
        for column, width in zip("ABCDEFGHI", (18, 14, 16, 14, 24, 20, 16, 22, 14), strict=True):
            ws.column_dimensions[column].width = width
        ws.freeze_panes = "B2"
        buffer = BytesIO()
        wb.save(buffer)
        AuditLog.objects.create(
            organization=scope_organization(),
            actor=request.user,
            action="registry_export",
            target_type="season_registry",
            payload={"rows": len(items), "group": criteria.group, "doc": criteria.doc_type, "status": criteria.status},
        )
        response = HttpResponse(
            buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = f'attachment; filename="season_documents_{timezone.localdate():%Y%m%d}.xlsx"'
        response["Cache-Control"] = "no-store"
        return response
