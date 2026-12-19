"""B12: initData Telegram Mini App проверяется по подписи бота; поддельные и устаревшие данные отклоняются."""

import json
import time
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from results.live_api.telegram_auth import InitDataError, sign, verify_init_data

TOKEN = "123456:TEST-TOKEN"


def _init_data(token=TOKEN, *, user_id=42, auth_date=None, extra=None, tamper=None):
    fields = {
        "query_id": "AAH-test",
        "user": json.dumps({"id": user_id, "first_name": "Тест"}, ensure_ascii=False, separators=(",", ":")),
        "auth_date": str(int(auth_date if auth_date is not None else time.time())),
        "start_param": "tok",
        **(extra or {}),
    }
    fields["hash"] = sign({k: v for k, v in fields.items()}, token)
    if tamper:
        fields.update(tamper)
    return urlencode(fields)


def test_valid_signature_returns_user():
    user = verify_init_data(_init_data(), TOKEN)
    assert user.id == 42 and user.start_param == "tok"


def test_signature_field_ignored_in_hmac():
    """Старые клиенты: hash посчитан без signature."""
    data = _init_data() + "&signature=abc"
    assert verify_init_data(data, TOKEN).id == 42


def test_signature_included_in_hmac_new_clients():
    """Новые клиенты Telegram: signature входит в строку проверки по токену бота (документация Mini Apps)."""
    data = _init_data(extra={"signature": "ed25519-sig"})
    assert verify_init_data(data, TOKEN).id == 42
    with pytest.raises(InitDataError):
        verify_init_data(_init_data(extra={"signature": "ed25519-sig"}, tamper={"signature": "other"}), TOKEN)


@pytest.mark.parametrize(
    "data",
    [
        _init_data(tamper={"user": json.dumps({"id": 1})}),  # подменён пользователь
        _init_data(token="999:OTHER"),  # подписано другим ботом
        _init_data(tamper={"hash": "0" * 64}),
        _init_data().replace("&hash=", "&nohash="),
        "",
        "user=1&user=2&hash=x",
    ],
)
def test_forged_data_rejected(data):
    with pytest.raises(InitDataError):
        verify_init_data(data, TOKEN)


def test_stale_and_future_rejected():
    with pytest.raises(InitDataError):
        verify_init_data(_init_data(auth_date=time.time() - 2 * 86400), TOKEN)
    with pytest.raises(InitDataError):
        verify_init_data(_init_data(auth_date=time.time() + 3600), TOKEN)
    with pytest.raises(InitDataError):
        verify_init_data(_init_data(), "")  # бот не настроен


@pytest.mark.django_db
def test_me_endpoint(client, settings):
    settings.BOT_TOKEN = TOKEN
    url = reverse("live_api:telegram-me")
    ok = client.get(url, HTTP_X_TELEGRAM_INIT_DATA=_init_data(user_id=777))
    assert ok.status_code == 200 and ok.json() == {"telegram_user_id": 777, "start_param": "tok"}
    assert ok["Cache-Control"] == "no-store"
    forged = client.get(url, HTTP_X_TELEGRAM_INIT_DATA=_init_data(token="999:OTHER"))
    assert forged.status_code == 403
    assert client.get(url).status_code == 403
