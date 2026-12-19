"""BL-59: вход на сайт (Telegram, пароль), ограничение попыток, журнал, политика «сайт только для сотрудников»."""

from unittest import mock

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from organizations.auth import bind_login_token
from organizations.models import AuditLog, Membership, Organization, OrgRole, RoleAssignment
from users.models import User

pytestmark = pytest.mark.django_db
PASSWORD = "Synthetic-pass-42"


@pytest.fixture(autouse=True)
def policy(settings):
    settings.SITE_STAFF_ONLY = True
    settings.ORGS_ROLES_SOURCE = "memberships"
    settings.MANAGE_APP_ENABLED = False
    settings.BOT_NAME = "test_bot"
    cache.clear()


def _user(email, role=None, *, superuser=False, tg_id=None):
    user = User.objects.create(email=email, is_approved=True, is_superuser=superuser, is_staff=superuser, tg_id=tg_id)
    user.set_password(PASSWORD)
    user.save()
    org = Organization.objects.get(slug="ksclub")
    membership, _ = Membership.objects.get_or_create(
        user=user, organization=org, defaults={"status": Membership.Status.ACTIVE}
    )
    if role:
        RoleAssignment.objects.get_or_create(membership=membership, role=OrgRole.objects.get(code=role))
    return user


def _login(client, login, password=PASSWORD, **extra):
    return client.post(reverse("users:site_login"), {"login": login, "password": password, "remember": "1", **extra})


def test_login_page_renders_both_ways(client):
    response = client.get(reverse("users:site_login"))
    body = response.content.decode()
    assert response.status_code == 200
    assert "t.me/test_bot?start=auth_" in body and 'name="password"' in body
    assert reverse("users:login_page") != reverse("users:site_login")
    assert client.get(reverse("users:login_page")).url.startswith(reverse("users:site_login"))


def test_competition_flow_keeps_comp_payload(client):
    client.get(reverse("users:site_login") + "?next=/competitions/7/apply/abc/")
    assert "start=comp_7_" in client.get(reverse("users:site_login")).content.decode()


def test_manager_password_login_case_insensitive_email(client, settings):
    _user("Manager@Example.com", OrgRole.MANAGER)
    response = _login(client, "manager@example.COM")
    assert response.status_code == 302 and response.url == reverse("school:index")
    settings.MANAGE_APP_ENABLED = True
    client2 = Client()
    assert _login(client2, "manager@example.com").url == "/manage/"
    log = AuditLog.objects.filter(action="site_login").first()
    assert log.payload["method"] == "password" and PASSWORD not in str(log.payload)


def test_superuser_lands_on_current_site(client, settings):
    settings.MANAGE_APP_ENABLED = True
    _user("root@example.com", superuser=True)
    assert _login(client, "root@example.com").url == reverse("school:index")
    assert client.get(reverse("school:index")).status_code == 200


def test_wrong_password_is_generic_and_rate_limited(client):
    _user("m2@example.com", OrgRole.ADMIN)
    for _ in range(5):
        response = _login(client, "m2@example.com", "wrong")
        assert response.status_code == 400 and "Неверный логин или пароль" in response.content.decode()
    unknown = _login(client, "nobody@example.com", "wrong")
    assert unknown.status_code == 400 and "Неверный логин или пароль" in unknown.content.decode()
    assert _login(client, "m2@example.com").status_code == 429  # и с верным паролем — подождать
    assert AuditLog.objects.filter(action="site_login_failed").count() == 7
    assert "_auth_user_id" not in client.session


def test_parent_cannot_use_site(client):
    _user("parent@example.com")
    response = _login(client, "parent@example.com")
    assert response.status_code == 403 and "для сотрудников" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_coach_blocked_while_coach_view_off(client):
    _user("coach@example.com", OrgRole.COACH)
    assert _login(client, "coach@example.com").status_code == 403


def test_existing_parent_session_is_closed_on_next_request(client):
    parent = _user("p2@example.com")
    client.force_login(parent)
    response = client.get(reverse("members:members_list"))
    assert response.status_code == 403 and "Кабинет" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_role_removed_closes_next_request(client):
    manager = _user("m3@example.com", OrgRole.MANAGER)
    client.force_login(manager)
    assert client.get(reverse("school:index")).status_code == 200
    RoleAssignment.objects.filter(membership__user=manager).delete()
    assert client.get(reverse("school:index")).status_code == 403


def test_manager_redirected_to_manage_except_legacy_pages(client, settings):
    settings.MANAGE_APP_ENABLED = True
    client.force_login(_user("m4@example.com", OrgRole.MANAGER))
    assert client.get(reverse("members:members_list")).url == "/manage/"
    # реестр сезона, проверка загрузок и доступ переехали в /manage/ (BL-58, C4)
    for name in ("school:season_registry", "document_review:list", "access:page"):
        assert client.get(reverse(name)).url == "/manage/"
    assert client.get(reverse("users:site_profile")).status_code == 200


def test_old_pages_redirect_superuser_to_manage(client, settings):
    settings.MANAGE_APP_ENABLED = True
    client.force_login(_user("s4@example.com", superuser=True))
    assert client.get(reverse("document_review:list")).url == "/manage/review"
    assert client.get(reverse("access:page")).url == "/manage/access"


@pytest.mark.parametrize(
    "path",
    ["/healthz/", "/robots.txt", "/live/", "/cabinet/", "/api/live/v1/events/", "/api/cabinet/v1/me/", "/login/"],
)
def test_public_paths_untouched_for_parent_session(client, path):
    client.force_login(_user("p3@example.com"))
    response = client.get(path)
    assert "для сотрудников" not in response.content.decode(errors="ignore")
    assert "_auth_user_id" in client.session


def test_telegram_login_by_polling(client):
    manager = _user("m5@example.com", OrgRole.MANAGER, tg_id=555001)
    client.get(reverse("users:site_login"))
    status = reverse("users:site_login_status")
    assert client.get(status).json() == {"redirect": None}
    bind_login_token(manager, client.session["telegram_token"])  # бот подтвердил вход
    assert client.get(status).json()["redirect"] == reverse("school:index")
    assert int(client.session["_auth_user_id"]) == manager.pk
    assert AuditLog.objects.filter(action="site_login", payload__method="telegram").exists()


def test_telegram_login_parent_gets_staff_page(client):
    parent = _user("p4@example.com", tg_id=555002)
    client.get(reverse("users:site_login"))
    bind_login_token(parent, client.session["telegram_token"])
    assert client.get(reverse("users:site_login_status")).json()["redirect"] == reverse("users:staff_only")
    assert "_auth_user_id" not in client.session


def test_forgot_password_sends_bot_link_and_link_sets_password(client):
    manager = _user("m6@example.com", OrgRole.MANAGER, tg_id=555003)
    with mock.patch("users.tasks.send_password_link.delay") as delay:
        response = client.post(reverse("users:site_login"), {"login": "m6@example.com", "action": "forgot"})
    assert "бот пришлёт ссылку" in response.content.decode()
    user_id, url = delay.call_args.args
    assert user_id == manager.pk and "/login/password/" in url
    path = url.split("testserver", 1)[1]
    new = "Another-synthetic-9"
    response = client.post(path, {"new_password1": new, "new_password2": new})
    assert response.status_code == 302
    manager.refresh_from_db()
    assert manager.check_password(new)
    assert client.get(path).context["validlink"] is False  # ссылка одноразовая


def test_forgot_without_telegram_same_answer(client):
    _user("m7@example.com", OrgRole.MANAGER)
    with mock.patch("users.tasks.send_password_link.delay") as delay:
        response = client.post(reverse("users:site_login"), {"login": "m7@example.com", "action": "forgot"})
        client.post(reverse("users:site_login"), {"login": "nobody@example.com", "action": "forgot"})
    assert "обратитесь к администратору" in response.content.decode()
    delay.assert_not_called()


def test_profile_password_change_and_unlink_telegram(client):
    manager = _user("m8@example.com", OrgRole.MANAGER, tg_id=555004)
    client.force_login(manager)
    new = "Profile-synthetic-7"
    response = client.post(
        reverse("users:site_profile"),
        {"action": "password", "old_password": PASSWORD, "new_password1": new, "new_password2": new},
    )
    assert response.status_code == 200 and "Пароль сохранён" in response.content.decode()
    client.post(reverse("users:site_profile"), {"action": "unlink_telegram"})
    manager.refresh_from_db()
    assert manager.check_password(new) and manager.tg_id is None


def test_password_link_task_respects_staging(settings):
    from users.tasks import send_password_link

    manager = _user("m9@example.com", OrgRole.MANAGER, tg_id=555005)
    settings.STAGING_MODE = True
    with mock.patch("telegram.Bot") as bot:
        assert send_password_link(manager.pk, "http://testserver/x") is False
        bot.assert_not_called()


def test_rate_limit_not_bypassed_by_forwarded_for(client):
    _user("m10@example.com", OrgRole.MANAGER)
    for i in range(20):
        client.post(
            reverse("users:site_login"),
            {"login": "m10@example.com", "password": "wrong"},
            HTTP_X_FORWARDED_FOR=f"198.51.100.{i}",  # адреса из документационного диапазона
        )
    response = client.post(
        reverse("users:site_login"),
        {"login": "m10@example.com", "password": PASSWORD},
        HTTP_X_FORWARDED_FOR="203.0.113.9",
    )
    assert response.status_code == 429
