"""Вход на сайт (BL-59): одна страница `/login/` — через Telegram (одноразовый вход через бота, `LoginTicket`)
или логином/e-mail и паролем. «Забыли пароль» — одноразовая ссылка от бота, если Telegram привязан.

Ограничение попыток по паролю — 5 за 15 минут на пару (адрес, логин), через кэш; ответ не раскрывает, есть ли
такой логин. Входы — в `AuditLog` (`site_login`, `site_login_failed`): без пароля, адрес — только хеш.
"""

from __future__ import annotations

import hashlib
import logging
import re
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.encoding import force_bytes
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.views import View
from django.views.decorators.cache import never_cache

from organizations.auth import consume_login_token, sync_identities
from organizations.models import AuditLog
from organizations.scoping import scope_organization

from . import site_access

logger = logging.getLogger(__name__)

COMPETITION_APPLY = re.compile(r"^/competitions/(?P<pk>\d+)/apply/")
MAX_ATTEMPTS = 5
MAX_ATTEMPTS_PER_LOGIN = 20  # с любых адресов: X-Forwarded-For подменяется
WINDOW_SECONDS = 15 * 60
REMEMBER_SECONDS = 30 * 24 * 3600
GENERIC_ERROR = "Неверный логин или пароль"
FORGOT_INFO = (
    "Если Telegram привязан к этой учётной записи, бот пришлёт ссылку для нового пароля. "
    "Если ссылка не пришла — обратитесь к администратору клуба."
)


def _client_ip(request) -> str:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR", "")) or "-"


def _ip_hash(request) -> str:
    return hashlib.sha256(f"{settings.SECRET_KEY}:{_client_ip(request)}".encode()).hexdigest()[:16]


def _attempts_key(request, login_value: str) -> str:
    login_hash = hashlib.sha256(login_value.strip().lower().encode()).hexdigest()[:16]
    return f"site-login:{_ip_hash(request)}:{login_hash}"


def _audit(request, action: str, user=None, **payload) -> None:
    AuditLog.objects.create(
        organization=scope_organization(),
        actor=user if getattr(user, "pk", None) else None,
        action=action,
        target_type="user",
        target_id=str(user.pk) if getattr(user, "pk", None) else "",
        payload={"ip": _ip_hash(request), **payload},
    )


def find_user(login_value: str):
    """Пользователь по e-mail или Telegram-логину, без учёта регистра."""
    value = (login_value or "").strip().lstrip("@")
    if not value:
        return None
    users = get_user_model().objects
    return users.filter(email__iexact=value).first() or users.filter(tg_username__iexact=value).first()


def _safe_next(request) -> str | None:
    raw = request.session.get("next_url") or request.GET.get("next") or request.POST.get("next")
    if raw and url_has_allowed_host_and_scheme(
        raw, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return raw
    return None


def _finish_login(request, user, *, method: str, remember: bool = True):
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.set_expiry(REMEMBER_SECONDS if remember else 0)
    request.session.pop("telegram_token", None)
    _audit(request, "site_login", user, method=method)
    organization = scope_organization()
    target = _safe_next(request)
    if not site_access.can_use_site(user, organization):
        if target and COMPETITION_APPLY.match(target):
            request.session.pop("next_url", None)
            return target  # заявка на соревнование по ссылке — прежний сценарий родителей, не ломаем
        # родитель, спортсмен, тренер без вида тренера — страница для сотрудников, сессия закрывается
        return None
    request.session.pop("next_url", None)
    if target and site_access.is_superuser(user):
        return target
    if target and target.startswith(("/documents/season/", "/documents/review/", "/access/", "/manage/")):
        return target
    return site_access.landing_url(user, organization)


def _telegram_link(request) -> str:
    """Ссылка в бота с одноразовым токеном; для заявки на соревнование — `comp_<id>_<токен>` (как раньше)."""
    bot = getattr(settings, "BOT_NAME", "") or ""
    token = secrets.token_urlsafe(32)
    request.session["telegram_token"] = token
    if not bot:
        return ""
    match = COMPETITION_APPLY.match(request.session.get("next_url") or "")
    payload = f"comp_{match.group('pk')}_{token}" if match else f"auth_{token}"
    return f"https://t.me/{bot}?start={payload}"


@method_decorator(never_cache, name="dispatch")
class SiteLoginView(View):
    template_name = "users/site_login.html"

    def _render(self, request, *, error="", info="", login_value="", status=200):
        organization = scope_organization()
        context = {
            "error": error,
            "info": info,
            "login_value": login_value,
            "telegram_link": _telegram_link(request),
            "organization_name": getattr(organization, "name", "") or "Клуб",
        }
        return render(request, self.template_name, context, status=status)

    def get(self, request):
        next_url = request.GET.get("next")
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            request.session["next_url"] = next_url
        if request.user.is_authenticated and site_access.can_use_site(request.user, scope_organization()):
            return redirect(site_access.landing_url(request.user, scope_organization()))
        info = "Пароль сохранён — войдите с новым паролем." if request.GET.get("password") else ""
        return self._render(request, info=info)

    def post(self, request):
        login_value = (request.POST.get("login") or "").strip()[:254]
        if request.POST.get("action") == "forgot":
            return self._forgot(request, login_value)
        key = _attempts_key(request, login_value)
        login_key = "site-login-any:" + hashlib.sha256(login_value.lower().encode()).hexdigest()[:16]
        attempts = cache.get(key, 0)
        if attempts >= MAX_ATTEMPTS or cache.get(login_key, 0) >= MAX_ATTEMPTS_PER_LOGIN:
            _audit(request, "site_login_failed", reason="rate_limited")
            return self._render(
                request, error="Слишком много попыток. Попробуйте через 15 минут.", login_value=login_value, status=429
            )
        user = find_user(login_value)
        password = request.POST.get("password") or ""
        if user is None:
            get_user_model()().set_password(password)  # то же время ответа, что и для существующего логина
        authenticated = user if user and user.is_active and user.check_password(password) else None
        if authenticated is None:
            cache.set(key, attempts + 1, WINDOW_SECONDS)
            cache.set(login_key, cache.get(login_key, 0) + 1, WINDOW_SECONDS)  # адрес можно подменить заголовком
            _audit(request, "site_login_failed", reason="bad_credentials")
            return self._render(request, error=GENERIC_ERROR, login_value=login_value, status=400)
        cache.delete(key)
        target = _finish_login(request, authenticated, method="password", remember=bool(request.POST.get("remember")))
        if target is None:
            from django.contrib.auth import logout

            logout(request)
            return site_access.staff_only_response(request)
        return redirect(target)

    def _forgot(self, request, login_value: str):
        key = "site-forgot:" + _attempts_key(request, login_value)
        if cache.get(key):
            return self._render(request, info=FORGOT_INFO, login_value=login_value)
        cache.set(key, 1, 60)
        user = find_user(login_value)
        sent = False
        if user and user.tg_id and user.is_active and site_access.can_use_site(user, scope_organization()):
            from .tasks import send_password_link

            uid = urlsafe_base64_encode(force_bytes(user.pk))
            path = reverse("users:site_password_set", args=[uid, default_token_generator.make_token(user)])
            send_password_link.delay(user.pk, request.build_absolute_uri(path))
            sent = True
        _audit(request, "site_password_link", user if sent else None, sent=sent)
        return self._render(request, info=FORGOT_INFO, login_value=login_value)


@method_decorator(never_cache, name="dispatch")
class SiteLoginStatusView(View):
    """Опрос страницы входа: бот подтвердил токен из этой сессии → вход и адрес перехода."""

    def get(self, request):
        token = request.session.get("telegram_token")
        if request.user.is_authenticated:
            return JsonResponse({"redirect": site_access.landing_url(request.user, scope_organization())})
        if not token:
            return JsonResponse({"redirect": None})
        from organizations.auth import _hash
        from organizations.models import LoginTicket

        if not LoginTicket.objects.filter(token_hash=_hash(token), used_at__isnull=True).exists():
            return JsonResponse({"redirect": None})
        user = consume_login_token(token)
        if user is None:
            return JsonResponse({"redirect": None})
        target = _finish_login(request, user, method="telegram")
        if target is None:
            from django.contrib.auth import logout

            logout(request)
            return JsonResponse({"redirect": reverse("users:staff_only")})
        return JsonResponse({"redirect": target})


class StaffOnlyView(View):
    def get(self, request):
        return site_access.staff_only_response(request)


@method_decorator(never_cache, name="dispatch")
class PasswordSetView(View):
    """Установка пароля по одноразовой ссылке от бота."""

    template_name = "users/password_set.html"

    def _user(self, uidb64, token):
        try:
            user = get_user_model().objects.get(pk=urlsafe_base64_decode(uidb64).decode())
        except Exception:
            return None
        return user if default_token_generator.check_token(user, token) else None

    def get(self, request, uidb64, token):
        user = self._user(uidb64, token)
        form = SetPasswordForm(user) if user else None
        return render(request, self.template_name, {"form": form, "validlink": user is not None})

    def post(self, request, uidb64, token):
        user = self._user(uidb64, token)
        if user is None:
            return render(request, self.template_name, {"validlink": False}, status=400)
        form = SetPasswordForm(user, request.POST)
        if not form.is_valid():
            return render(request, self.template_name, {"form": form, "validlink": True}, status=400)
        form.save()
        _audit(request, "site_password_set", user, via="bot_link")
        return redirect(reverse("users:site_login") + "?password=1")


@method_decorator(never_cache, name="dispatch")
class SiteProfileView(View):
    template_name = "users/site_profile.html"

    def _render(self, request, *, password_form=None, info="", status=200):
        user = request.user
        form = password_form or (PasswordChangeForm(user) if user.has_usable_password() else SetPasswordForm(user))
        return render(
            request,
            self.template_name,
            {
                "password_form": form,
                "info": info,
                "login_name": user.email or user.tg_username or "",
                "back_url": site_access.landing_url(user, scope_organization()),
            },
            status=status,
        )

    def get(self, request):
        if not request.user.is_authenticated:
            return redirect(reverse("users:site_login") + "?next=/profile/")
        return self._render(request)

    def post(self, request):
        user = request.user
        if not user.is_authenticated:
            return redirect("users:site_login")
        action = request.POST.get("action")
        if action == "unlink_telegram":
            if not user.has_usable_password():
                return self._render(request, info="Сначала задайте пароль — иначе войти будет нечем.", status=400)
            user.tg_id = None
            user.save(update_fields=["tg_id"])
            sync_identities(user)
            _audit(request, "site_telegram_unlinked", user)
            return self._render(request, info="Telegram отвязан.")
        form_class = PasswordChangeForm if user.has_usable_password() else SetPasswordForm
        form = form_class(user, request.POST)
        if not form.is_valid():
            return self._render(request, password_form=form, status=400)
        form.save()
        update_session_auth_hash(request, user)
        _audit(request, "site_password_set", user, via="profile")
        return self._render(request, info="Пароль сохранён.")
