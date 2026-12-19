"""Кто пускается на сайт (BL-59, решение владельца 19.12).

Сайт — только суперпользователь и роли owner/admin/manager в активном членстве текущей организации. Родители,
спортсмены, тренеры (пока вид тренера выключен, BL-60) — на сайт не входят: сессия закрывается, показывается
страница «Сайт для сотрудников клуба» со ссылкой на Кабинет в Telegram.

Проверка — на каждом запросе (middleware), а не только при входе: роль сняли — следующий запрос закрыт.
Анонимные запросы и вход по токену (DRF, вебхуки, сервисные API) middleware не трогает — у них своя проверка.
"""

from __future__ import annotations

import re

from django.conf import settings
from django.contrib.auth import logout
from django.shortcuts import redirect, render

from organizations.models import OrgRole
from organizations.permissions import roles_for

SITE_ROLES = frozenset({OrgRole.OWNER, OrgRole.ADMIN, OrgRole.MANAGER})

# Пути, которые политика не трогает: публичные приложения, их API, вход/выход, вебхуки и сервисные API,
# статика. Заявка на соревнование по ссылке (`comp_<id>_<токен>`) — родительский сценарий, не ломаем.
EXEMPT_PATTERNS = [
    re.compile(p)
    for p in (
        r"^/live/",
        r"^/cabinet/",
        r"^/api/",  # API: live, cabinet (свой вход по initData), сервисные; manage — своя проверка прав
        r"^/healthz/$",
        r"^/robots\.txt$",
        r"^/favicon\.ico$",
        r"^/static/",
        r"^/media/",
        r"^/login/",
        r"^/login_page/$",
        r"^/logout/$",
        r"^/telegram-callback/",
        r"^/staff-only/$",
        r"^/integrations/",
        r"^/competitions/\d+/apply/",
    )
]
# Страницы прежнего интерфейса, которые ещё не переехали в /manage/ — менеджеру остаются доступны (BL-58)
# Что остаётся менеджеру вне /manage/ при включённом кабинете: реестр сезона, проверка загрузок и доступ переехали
# в /manage/ (C4) — прежние адреса ведут туда же.
MANAGER_LEGACY_PATTERNS = [re.compile(p) for p in (r"^/manage/", r"^/profile/")]


def is_superuser(user) -> bool:
    return bool(getattr(user, "is_authenticated", False) and user.is_superuser and user.is_active)


def staff_roles(user, organization=None) -> set[str]:
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return set()
    return roles_for(user, organization) & SITE_ROLES


def org_flag(organization, name: str) -> bool:
    """Флаг организации в `Organization.settings` (включает владелец в админке); по умолчанию выключен."""
    if organization is None:
        return False
    return bool((getattr(organization, "settings", None) or {}).get(name, False))


def coach_enabled(organization) -> bool:
    """Вид тренера в /manage/ (BL-60): `settings["manage_coach_enabled"]`."""
    return org_flag(organization, "manage_coach_enabled")


def file_delete_enabled(organization) -> bool:
    """Удаление файлов из очереди «Файлы без спортсмена»: `settings["manage_file_delete_enabled"]`."""
    return org_flag(organization, "manage_file_delete_enabled")


def can_use_site(user, organization=None) -> bool:
    if is_superuser(user):
        return True
    if staff_roles(user, organization):
        return True
    if coach_enabled(organization) and OrgRole.COACH in roles_for(user, organization):
        return True
    return False


def manage_app_enabled() -> bool:
    return bool(getattr(settings, "MANAGE_APP_ENABLED", False))


def landing_url(user, organization=None) -> str:
    """Куда после входа: суперпользователь — текущий сайт; менеджер — /manage/ (если кабинет включён)."""
    from django.urls import reverse

    if is_superuser(user) or not manage_app_enabled():
        return reverse("school:index")
    return "/manage/"


def cabinet_link() -> str:
    bot = getattr(settings, "BOT_NAME", "") or ""
    app = getattr(settings, "CABINET_TELEGRAM_APP", "cabinet") or "cabinet"
    return f"https://t.me/{bot}/{app}" if bot else ""


def staff_only_response(request):
    return render(request, "users/staff_only.html", {"cabinet_link": cabinet_link()}, status=403)


class SiteAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not getattr(settings, "SITE_STAFF_ONLY", True):
            return self.get_response(request)
        user = getattr(request, "user", None)
        path = request.path_info
        if user is None or not user.is_authenticated or any(p.match(path) for p in EXEMPT_PATTERNS):
            return self.get_response(request)
        from organizations.scoping import scope_organization

        organization = scope_organization()
        if not can_use_site(user, organization):
            logout(request)
            return staff_only_response(request)
        if (
            manage_app_enabled()
            and not is_superuser(user)
            and not path.startswith("/admin/")
            and not any(p.match(path) for p in MANAGER_LEGACY_PATTERNS)
        ):
            return redirect("/manage/")  # прежний интерфейс для менеджера закрыт (BL-59)
        return self.get_response(request)
