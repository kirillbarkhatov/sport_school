"""Проверка документов из Кабинета сотрудником (BL-38, экран А3): /documents/review/.

Пока — только суперпользователь (решение BL-45). Файл открывается здесь же, каждый просмотр — в журнал.
"""

from __future__ import annotations

import datetime as dt

from django.contrib import messages
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.views import View
from django.views.generic import TemplateView

from access.services import audit
from access.views import SuperuserRequiredMixin
from organizations.scoping import scope_organization
from school import document_status as ds
from school.models import AthleteDocument, DocumentType

from . import submissions
from .models import DocumentSubmission


class ReviewListView(SuperuserRequiredMixin, TemplateView):
    template_name = "cabinet/review.html"

    def get(self, request, *args, **kwargs):
        from users.site_access import manage_app_enabled

        if manage_app_enabled():
            return redirect("/manage/review")  # BL-58: раздел переехал в кабинет менеджера
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        base = DocumentSubmission.objects.select_related("athlete__person", "submitted_by", "athlete_document")
        pending = list(base.filter(status=DocumentSubmission.Status.PENDING).order_by("created_at"))
        current = {
            (link.athlete_id, link.doc_type): link
            for link in AthleteDocument.objects.filter(
                athlete_id__in={s.athlete_id for s in pending}, is_actual=True, doc_type__in=submissions.SUBMIT_TYPES
            )
        }
        for item in pending:
            item.current = current.get((item.athlete_id, item.doc_type))
            item.dated = item.doc_type in ds.DATED
        context.update(
            pending=pending,
            decided=base.exclude(status=DocumentSubmission.Status.PENDING).order_by("-reviewed_at")[:30],
            types=[(t, DocumentType(t).label) for t in submissions.SUBMIT_TYPES],
            reasons=submissions.REJECT_REASONS,
        )
        return context


class ReviewFileView(SuperuserRequiredMixin, View):
    def get(self, request, pk: int):
        item = get_object_or_404(DocumentSubmission.objects.select_related("document"), pk=pk)
        audit(scope_organization(), request.user, "document_submission_view", "document_submission", item.pk)
        document = item.document
        if not document.file:
            raise Http404
        response = FileResponse(
            document.file.open("rb"),
            as_attachment=False,
            filename=document.original_name or "document",
            content_type=document.mime_type or "application/octet-stream",
        )
        response["Cache-Control"] = "no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ReviewActionView(SuperuserRequiredMixin, View):
    def post(self, request, pk: int):
        item = get_object_or_404(DocumentSubmission, pk=pk)
        action = request.POST.get("action")
        try:
            if action == "accept":
                raw = request.POST.get("valid_until", "").strip()
                valid_until = dt.date.fromisoformat(raw) if raw else None
                submissions.accept(
                    item,
                    reviewer=request.user,
                    doc_type=request.POST.get("doc_type", item.doc_type),
                    valid_until=valid_until,
                    organization=scope_organization(),
                )
                messages.success(request, "Документ принят.")
            elif action == "reject":
                reason = request.POST.get("reason", "")
                if reason == "other":
                    reason = request.POST.get("reason_text", "")
                submissions.reject(item, reviewer=request.user, reason=reason, organization=scope_organization())
                messages.success(request, "Документ отклонён, представителю придёт сообщение.")
            else:
                messages.error(request, "Неизвестное действие.")
        except ValueError as exc:  # SubmissionError и неверная дата
            messages.error(request, str(exc) if isinstance(exc, submissions.SubmissionError) else "Неверная дата.")
        return redirect("document_review:list")
