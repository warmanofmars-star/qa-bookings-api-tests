"""Токен доступа (§8 Auth): устройство JWT и отказ 401 для подделок.

Секрет подписи не нужен и не используется: подделки собираются из настоящих
токенов (utils/jwt_tokens.py), порча меняет декодированные байты части токена.
Каждый случай проверяется на GET /api/auth/me и GET /api/bookings; перед подделкой
тот же эндпоинт принимает исходный токен — значит, 401 вызван именно порчей.
Просроченный токен не проверяется: без секрета его не подделать, а ждать
expiresIn (час) нельзя — пробел записан в docs/COVERAGE.md.
"""

import base64

import pytest

from api.bookings_api import BookingsApi
from utils import jwt_tokens
from utils.assertions import assert_error

pytestmark = pytest.mark.br("§8")


def test_token_is_jwt_with_declared_lifetime(auth_api, new_user):
    user = new_user()

    response = auth_api.login({"email": user.email, "password": user.password})

    assert response.status_code == 200, response.text
    session = response.json()
    token = session["accessToken"]
    header = jwt_tokens.header(token)  # заодно проверяет три части
    assert header.get("alg"), f"JWT header has no alg: {header}"
    claims = jwt_tokens.payload(token)
    if "iat" in claims and "exp" in claims:
        assert claims["exp"] - claims["iat"] == session["expiresIn"], (
            f"exp - iat = {claims['exp'] - claims['iat']}, expiresIn = {session['expiresIn']}"
        )


def basic_scheme(user):
    pair = f"{user.email}:{user.password}".encode()
    return f"Basic {base64.b64encode(pair).decode()}"


# Подделка: (пользователь теста, другие токены) → значение заголовка Authorization.
FORGERIES = {
    "sub-of-other-user": lambda user, other: (
        f"Bearer {jwt_tokens.with_payload(user.token, sub=other['admin_id'])}"
    ),
    "role-admin": lambda user, other: f"Bearer {jwt_tokens.with_payload(user.token, role='admin')}",
    "alg-none": lambda user, other: f"Bearer {jwt_tokens.alg_none(user.token)}",
    "signature-of-other-token": lambda user, other: (
        f"Bearer {jwt_tokens.with_signature_of(user.token, other['anna_token'])}"
    ),
    "no-signature": lambda user, other: f"Bearer {jwt_tokens.without_signature(user.token)}",
    "basic-scheme": lambda user, other: basic_scheme(user),
    "no-bearer-word": lambda user, other: user.token,
    "empty-bearer": lambda user, other: "Bearer ",
}


def call(endpoint, base_url, auth_api, authorization, user):
    """Запрос к эндпоинту с заголовком Authorization целиком."""
    if endpoint == "me":
        return auth_api.me(authorization=authorization)
    api = BookingsApi(
        base_url, authorization=authorization, created_ids=user.bookings_api.created_ids
    )
    return api.list()


@pytest.mark.parametrize("endpoint", ["me", "bookings"])
@pytest.mark.parametrize("forge", FORGERIES.values(), ids=FORGERIES.keys())
def test_forged_authorization_is_rejected(
    base_url, auth_api, new_user, user_token, admin_token, forge, endpoint
):
    user = new_user()
    admin = auth_api.me(admin_token)
    assert admin.status_code == 200, admin.text
    other = {"admin_id": admin.json()["id"], "anna_token": user_token}
    # Контроль: исходный токен принимается этим эндпоинтом.
    control = call(endpoint, base_url, auth_api, f"Bearer {user.token}", user)
    assert control.status_code == 200, f"Original token is not accepted: {control.text}"

    response = call(endpoint, base_url, auth_api, forge(user, other), user)

    assert_error(response, 401, "UNAUTHORIZED")
