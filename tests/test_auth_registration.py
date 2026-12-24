"""Регистрация и вход (§2, §8, BR-11): POST /api/auth/register, /login, GET /api/auth/me.

Каждый тест создаёт своих пользователей с e-mail <u№>.<метка теста>@auth.autotest.qa.
id из ответа 201 сразу попадает в реестр (created_users), даже если тест ждал
400 или 409; после теста брони пользователя удаляет admin, а сам пользователь
удаляется из MongoDB по точному _id (db/users_db.py).
"""

import pytest

from api.auth_api import TEST_DOMAIN
from api.bookings_api import BookingsApi
from api.statistics_api import StatisticsApi
from data.builders import booking_payload, user_payload
from utils.assertions import assert_error
from utils.contract import SPEC

pytestmark = pytest.mark.br("§8")

USER_FIELDS = set(SPEC["components"]["schemas"]["User"]["properties"])
SECRET_KEY_PARTS = ("password", "hash")


# --- Помощники ----------------------------------------------------------------------------


def stored_secrets(users_db, user_id):
    """Значения полей документа пользователя, которых нет в схеме User (хэш пароля и т. п.)."""
    document = users_db.find_by_id(user_id)
    assert document is not None, f"User {user_id} is not in MongoDB"
    return [
        value
        for key, value in document.items()
        if key != "_id" and key not in USER_FIELDS and isinstance(value, str) and len(value) >= 8
    ]


def secret_keys(data, path=""):
    """Пути ключей с password / hash на любой глубине тела."""
    found = []
    if isinstance(data, dict):
        for key, value in data.items():
            where = f"{path}/{key}"
            if any(part in key.lower() for part in SECRET_KEY_PARTS):
                found.append(where)
            found += secret_keys(value, where)
    elif isinstance(data, list):
        for index, value in enumerate(data):
            found += secret_keys(value, f"{path}/{index}")
    return found


def assert_no_password(response, password, secrets):
    """Ни пароля, ни хэша, ни поля с password / hash в имени — ни в одном поле ответа."""
    keys = secret_keys(response.json())
    assert not keys, f"Response has password fields {keys}: {response.text}"
    leaked = [value for value in [password, *secrets] if value in response.text]
    assert not leaked, f"Response contains the password or its hash: {response.text}"


def login(api, email, password):
    response = api.login({"email": email, "password": password})
    assert response.status_code == 200, f"Login failed: {response.status_code} {response.text}"
    return response


def assert_not_created(register_api, created_users, email):
    """После отказа пользователя нет: правильная регистрация с тем же e-mail → 201."""
    response = register_api.register(user_payload(created_users, email=email))
    assert response.status_code == 201, (
        f"User {email} seems to exist after a rejected registration: "
        f"{response.status_code} {response.text}"
    )


def assert_rejected(register_api, created_users, body, field):
    """400 VALIDATION_ERROR с полем; если e-mail правильный — пользователь не создан."""
    assert_error(register_api.register(body), 400, "VALIDATION_ERROR", fields=[field])
    email = body.get("email")
    if isinstance(email, str) and email.endswith(f".{created_users.label}@{TEST_DOMAIN}"):
        assert_not_created(register_api, created_users, email)


def register(register_api, body):
    response = register_api.register(body)
    assert response.status_code == 201, response.text
    return response.json()


# --- 1. Регистрация и весь путь нового пользователя ----------------------------------------


def test_registration_returns_user_without_password(register_api, created_users, users_db):
    body = user_payload(created_users)

    response = register_api.register(body)

    assert response.status_code == 201, response.text
    user = response.json()
    assert user["email"] == body["email"], response.text
    assert user["name"] == body["name"], response.text
    assert user["role"] == "user", response.text
    assert_no_password(response, body["password"], stored_secrets(users_db, user["id"]))


def test_new_user_logs_in_and_me_matches(register_api, created_users, users_db):
    body = user_payload(created_users)
    user = register(register_api, body)
    secrets = stored_secrets(users_db, user["id"])

    response = login(register_api, body["email"], body["password"])

    session = response.json()
    assert session["tokenType"] == "Bearer", response.text
    assert isinstance(session["expiresIn"], int) and session["expiresIn"] >= 1, response.text
    assert session["user"] == user, f"Login user differs from the registered one: {response.text}"
    assert_no_password(response, body["password"], secrets)

    me = register_api.me(session["accessToken"])
    assert me.status_code == 200, me.text
    expected = {key: user[key] for key in ("id", "email", "name", "role")}
    assert {key: me.json().get(key) for key in expected} == expected, me.text
    assert_no_password(me, body["password"], secrets)


@pytest.mark.br("BR-08")
@pytest.mark.br("BR-10")
def test_new_user_sees_only_own_booking(base_url, new_user):
    user = new_user()
    payload = {**booking_payload(), "email": user.email}
    created = user.bookings_api.create(payload)
    assert created.status_code == 201, created.text
    booking = created.json()

    # Контракт списка охраняют test_contract.py и test_access_matrix.py (на rc — #13);
    # здесь проверяется только видимость (BR-08), как в test_search.py.
    listed = BookingsApi(base_url, user.token, check_contract=False).list(limit=100)

    assert listed.status_code == 200, listed.text
    page = listed.json()
    assert [item["id"] for item in page["items"]] == [booking["id"]], listed.text
    assert page["total"] == 1, listed.text
    assert booking["ownerId"] == user.id, created.text

    statistics = StatisticsApi(base_url, user.token).get()
    assert statistics.status_code == 200, statistics.text
    assert statistics.json() == {
        "scope": "own",
        "total": 1,
        "byStatus": {"pending": 1, "confirmed": 0, "cancelled": 0},
        "byCategory": {"standard": 1, "deluxe": 0, "suite": 0},
        "totalRevenue": 0,
    }, statistics.text


# --- 2. Повтор e-mail -----------------------------------------------------------------------


@pytest.mark.br("BR-11")
def test_duplicate_email_is_rejected(register_api, created_users):
    first = user_payload(created_users)
    user = register(register_api, first)
    second = user_payload(created_users, email=first["email"])

    response = register_api.register(second)

    assert_error(response, 409, "EMAIL_ALREADY_REGISTERED", fields=["email"])
    # Первый пользователь не изменился: старый пароль подходит, имя прежнее.
    session = login(register_api, first["email"], first["password"]).json()
    assert session["user"]["id"] == user["id"], session
    assert session["user"]["name"] == first["name"], session
    assert_error(
        register_api.login({"email": first["email"], "password": second["password"]}),
        401,
        "INVALID_CREDENTIALS",
    )


# --- 3. Правила полей -----------------------------------------------------------------------


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("length", [7, 65])
def test_password_of_wrong_length_is_rejected(register_api, created_users, length):
    body = user_payload(created_users, password="p" * length)
    assert_rejected(register_api, created_users, body, "password")


@pytest.mark.parametrize("length", [8, 64])
def test_password_of_boundary_length_is_accepted(register_api, created_users, length):
    body = user_payload(created_users, password="p" * length)

    register(register_api, body)

    login(register_api, body["email"], body["password"])


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("length", [1, 101])
def test_name_of_wrong_length_is_rejected(register_api, created_users, length):
    body = user_payload(created_users, name="N" * length)
    assert_rejected(register_api, created_users, body, "name")


@pytest.mark.parametrize("length", [2, 100])
def test_name_of_boundary_length_is_accepted(register_api, created_users, length):
    body = user_payload(created_users, name="N" * length)

    user = register(register_api, body)

    assert user["name"] == body["name"]


INVALID_EMAILS = {
    "no-at": "u.{label}.auth.autotest.qa",
    "no-local-part": "@auth.autotest.qa",
    "no-domain": "u.{label}@",
    "space": "u {label}@auth.autotest.qa",
    "two-at": "u.{label}@@auth.autotest.qa",
}


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("email", INVALID_EMAILS.values(), ids=INVALID_EMAILS.keys())
def test_invalid_email_is_rejected(register_api, created_users, email):
    body = user_payload(created_users, email=email.format(label=created_users.label))
    assert_rejected(register_api, created_users, body, "email")


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field", ["email", "password", "name"])
def test_missing_field_is_rejected(register_api, created_users, field):
    body = user_payload(created_users)
    email = body["email"]
    del body[field]

    assert_error(register_api.register(body), 400, "VALIDATION_ERROR", fields=[field])

    assert_not_created(register_api, created_users, email)


@pytest.mark.br("BR-11")
def test_empty_body_names_every_field(register_api):
    response = register_api.register({})
    assert_error(response, 400, "VALIDATION_ERROR", fields=["email", "password", "name"])


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("value", [12345678, None], ids=["number", "null"])
@pytest.mark.parametrize("field", ["email", "password", "name"])
def test_field_of_wrong_type_is_rejected(register_api, created_users, field, value):
    body = user_payload(created_users)
    body[field] = value
    assert_rejected(register_api, created_users, body, field)


# --- 4. Повышение прав при регистрации ------------------------------------------------------


@pytest.mark.br("BR-09")
def test_role_admin_in_registration_gives_no_admin_rights(
    request, base_url, register_api, created_users
):
    body = user_payload(created_users, role="admin")

    response = register_api.register(body)

    # Лишнее поле role спекой не запрещено и не разрешено: допустимы 201 и 400.
    request.node.user_properties.append(("register_with_role_status", response.status_code))
    if response.status_code == 400:
        assert_error(response, 400, "VALIDATION_ERROR")
        return
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "user", f"Registered with role admin: {response.text}"

    session = login(register_api, body["email"], body["password"]).json()
    assert session["user"]["role"] == "user", session
    me = register_api.me(session["accessToken"])
    assert me.status_code == 200 and me.json()["role"] == "user", me.text

    # На деле: удалить бронь может только admin (BR-09) → 403.
    user = created_users.get(response.json()["id"])
    api = BookingsApi(base_url, session["accessToken"], created_ids=user.bookings)
    booking = api.create({**booking_payload(), "email": body["email"]})
    assert booking.status_code == 201, booking.text
    assert_error(api.delete(booking.json()["id"]), 403, "FORBIDDEN")


# --- 5. Вход --------------------------------------------------------------------------------


def test_unknown_email_and_wrong_password_look_the_same(register_api, created_users):
    body = user_payload(created_users)
    register(register_api, body)

    wrong_password = register_api.login({"email": body["email"], "password": "Wrong-pass-1"})
    unknown_email = register_api.login({"email": created_users.email(), "password": "Wrong-pass-1"})

    assert_error(wrong_password, 401, "INVALID_CREDENTIALS")
    assert_error(unknown_email, 401, "INVALID_CREDENTIALS")
    assert wrong_password.json() == unknown_email.json(), (
        "The answer tells whether the e-mail is registered:\n"
        f"wrong password: {wrong_password.text}\nunknown e-mail: {unknown_email.text}"
    )


LOGIN_REJECTS = {
    "no-email": ("email", lambda body: {"password": body["password"]}),
    "no-password": ("password", lambda body: {"email": body["email"]}),
    "bad-email-format": ("email", lambda body: {**body, "email": "not-an-email"}),
}


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("field, make", LOGIN_REJECTS.values(), ids=LOGIN_REJECTS.keys())
def test_invalid_login_request_is_rejected(register_api, created_users, field, make):
    body = user_payload(created_users)
    register(register_api, body)
    credentials = {"email": body["email"], "password": body["password"]}

    response = register_api.login(make(credentials))

    assert_error(response, 400, "VALIDATION_ERROR", fields=[field])
