"""Матрица доступа из docs/COVERAGE.md, раздел 4: операция × роль → ожидаемый ответ.

Роли: anonymous (без токена), invalid-token (заведомо невалидный Bearer),
owner (anna), other (mark), admin. {id} — свежая бронь anna в статусе pending
для каждого кейса.

Ожидание в таблицах:
- число — успешный статус-код;
- пара (статус, error.code) — ошибка, проверяется через assert_error (ErrorResponse, BR-11);
- список пар — допустим любой из ответов (открытый вопрос Q1, см. test_delete_booking).

Маркеры: кейсы 401 и GET-me — §8; owner для своих броней — §2; other и admin — BR-08;
удаление — BR-09; статистика — BR-10. После операций изменения бронь перечитывается
от имени admin (readback_api): изменилась ли она на самом деле.
"""

import pytest

from config import ADMIN, OTHER_USER, USER
from data.builders import booking_payload, replace_payload
from utils.assertions import assert_error

UNAUTHORIZED = (401, "UNAUTHORIZED")
FORBIDDEN = (403, "FORBIDDEN")
NOT_FOUND = (404, "NOT_FOUND")

NEW_NOTES = "Changed by access matrix"

# Имена фикстур клиентов по ролям: клиент берётся в тесте через request.getfixturevalue.
BOOKINGS_API = {
    "anonymous": "anonymous_bookings_api",
    "invalid-token": "invalid_token_bookings_api",
    "owner": "user_bookings_api",
    "other": "other_user_bookings_api",
    "admin": "admin_bookings_api",
}
STATISTICS_API = {
    "anonymous": "anonymous_statistics_api",
    "invalid-token": "invalid_token_statistics_api",
    "owner": "user_statistics_api",
    "other": "other_user_statistics_api",
    "admin": "admin_statistics_api",
}
TOKEN = {
    "anonymous": None,
    "invalid-token": "invalid_token",
    "owner": "user_token",
    "other": "other_user_token",
    "admin": "admin_token",
}

# Маркеры по ролям; роль не названа (кейсы 401, GET-me) — §8.
BOOKING_RULES = {"owner": ["§2"], "other": ["BR-08"], "admin": ["BR-08"]}
DELETE_RULES = {"owner": ["BR-09"], "other": ["BR-08", "BR-09"], "admin": ["BR-08", "BR-09"]}
STATISTICS_RULES = {"owner": ["BR-10"], "other": ["BR-10"], "admin": ["BR-10"]}


def cases(operation, owner, other, admin, rules=None):
    """Строка матрицы: pytest.param(role, expected) для пяти ролей, id "GET-booking/other".

    anonymous и invalid-token всегда ждут 401; rules — {роль: [правила]}, по умолчанию §8.
    """
    expected = {
        "anonymous": UNAUTHORIZED,
        "invalid-token": UNAUTHORIZED,
        "owner": owner,
        "other": other,
        "admin": admin,
    }
    rules = rules or {}
    return [
        pytest.param(
            role,
            outcome,
            id=f"{operation}/{role}",
            marks=[pytest.mark.br(rule) for rule in rules.get(role, ["§8"])],
        )
        for role, outcome in expected.items()
    ]


def get_booking(readback_api, booking_id):
    """Текущая бронь от имени admin, без проверки контракта GET."""
    response = readback_api.get(booking_id)
    assert response.status_code == 200, f"Booking {booking_id} is not readable: {response.text}"
    return response.json()


def assert_unchanged(readback_api, before):
    """После отказа бронь та же, что до запроса: все поля, включая updatedAt."""
    after = get_booking(readback_api, before["id"])
    assert after == before, f"Booking changed after a rejected request:\n{before}\n{after}"


# --- GET /api/auth/me ---------------------------------------------------------------------

ME = {"owner": (USER, "user"), "other": (OTHER_USER, "user"), "admin": (ADMIN, "admin")}


@pytest.mark.parametrize("role, expected", cases("GET-me", 200, 200, 200))
def test_get_me(request, auth_api, role, expected):
    token = request.getfixturevalue(TOKEN[role]) if TOKEN[role] else None

    response = auth_api.me(token)

    if expected == UNAUTHORIZED:
        assert_error(response, *expected)
        return
    assert response.status_code == expected, response.text
    credentials, user_role = ME[role]
    body = response.json()
    assert body["email"] == credentials["email"], response.text
    assert body["role"] == user_role, response.text


# --- GET /api/bookings, POST /api/bookings ------------------------------------------------


@pytest.mark.parametrize("role, expected", cases("GET-bookings", 200, 200, 200, BOOKING_RULES))
def test_list_bookings(request, role, expected):
    api = request.getfixturevalue(BOOKINGS_API[role])

    response = api.list()

    if expected == UNAUTHORIZED:
        assert_error(response, *expected)
        return
    # Что именно попадает в список (свои / все) — tests/test_data_access.py.
    assert response.status_code == expected, response.text


@pytest.mark.parametrize("role, expected", cases("POST-booking", 201, 201, 201, BOOKING_RULES))
def test_create_booking(request, role, expected):
    api = request.getfixturevalue(BOOKINGS_API[role])

    # Если аноним всё же создаст бронь (дефект), её уберёт реестр клиента.
    response = api.create(booking_payload())

    if expected == UNAUTHORIZED:
        assert_error(response, *expected)
        return
    assert response.status_code == expected, response.text


# --- GET /api/bookings/{id} ---------------------------------------------------------------


@pytest.mark.parametrize("role, expected", cases("GET-booking", 200, NOT_FOUND, 200, BOOKING_RULES))
def test_get_booking(request, booking_in_status, role, expected):
    booking = booking_in_status("pending")
    api = request.getfixturevalue(BOOKINGS_API[role])

    response = api.get(booking["id"])

    if isinstance(expected, tuple):
        assert_error(response, *expected)
        return
    assert response.status_code == expected, response.text
    assert response.json()["id"] == booking["id"], response.text


# --- PUT / PATCH /api/bookings/{id}, PATCH /api/bookings/{id}/status ----------------------


def modify(operation, api, booking):
    """Выполняет операцию изменения над бронью."""
    if operation == "PUT-booking":
        return api.replace(booking["id"], replace_payload(booking, notes=NEW_NOTES))
    if operation == "PATCH-booking":
        return api.update(booking["id"], {"notes": NEW_NOTES})
    return api.change_status(booking["id"], "cancelled")


def assert_modified(operation, after):
    """Перечитанная бронь отражает успешное изменение."""
    if operation == "PATCH-status":
        assert after["status"] == "cancelled", after
    else:
        assert after["notes"] == NEW_NOTES, after


MODIFY_CASES = [
    pytest.param(operation, *case.values, id=case.id, marks=case.marks)
    for operation in ("PUT-booking", "PATCH-booking", "PATCH-status")
    for case in cases(operation, 200, NOT_FOUND, 200, BOOKING_RULES)
]


@pytest.mark.parametrize("operation, role, expected", MODIFY_CASES)
def test_modify_booking(request, booking_in_status, readback_api, operation, role, expected):
    booking = booking_in_status("pending")
    before = get_booking(readback_api, booking["id"])
    api = request.getfixturevalue(BOOKINGS_API[role])

    response = modify(operation, api, before)

    if isinstance(expected, tuple):
        assert_error(response, *expected)
        assert_unchanged(readback_api, before)
        return
    assert response.status_code == expected, response.text
    assert_modified(operation, get_booking(readback_api, booking["id"]))


# --- DELETE /api/bookings/{id} ------------------------------------------------------------

# Открытый вопрос Q1 (COVERAGE.md, раздел 5): чужая бронь от user — 403 по BR-09
# или 404 по BR-08. Спецификация противоречит сама себе, поэтому принимаем оба
# ответа, но жёстко проверяем главное: бронь не удалена.
Q1_OTHER_DELETE = [FORBIDDEN, NOT_FOUND]


@pytest.mark.parametrize(
    "role, expected", cases("DELETE-booking", FORBIDDEN, Q1_OTHER_DELETE, 204, DELETE_RULES)
)
def test_delete_booking(request, booking_in_status, readback_api, role, expected):
    booking = booking_in_status("pending")
    before = get_booking(readback_api, booking["id"])
    api = request.getfixturevalue(BOOKINGS_API[role])

    response = api.delete(booking["id"])

    if expected == 204:
        assert response.status_code == 204, response.text
        # Read-back проверяет только факт удаления; формат 404 охраняют кейсы GET-booking.
        gone = readback_api.get(booking["id"])
        assert gone.status_code == 404, f"Deleted booking is still readable: {gone.text}"
        return

    allowed = expected if isinstance(expected, list) else [expected]
    # Фактический ответ виден в отчёте (например, --junitxml): ответ на Q1.
    request.node.user_properties.append(("delete_status", response.status_code))
    codes = dict(allowed)
    assert response.status_code in codes, (
        f"Expected one of {sorted(codes)}, got {response.status_code}: {response.text}"
    )
    assert_error(response, response.status_code, codes[response.status_code])
    assert_unchanged(readback_api, before)


# --- GET /api/statistics ------------------------------------------------------------------


@pytest.mark.parametrize(
    "role, expected", cases("GET-statistics", "own", "own", "all", STATISTICS_RULES)
)
def test_statistics_scope(request, role, expected):
    api = request.getfixturevalue(STATISTICS_API[role])

    response = api.get()

    if expected == UNAUTHORIZED:
        assert_error(response, *expected)
        return
    # Подсчёты (total, byStatus, totalRevenue) здесь не проверяются — только scope.
    assert response.status_code == 200, response.text
    assert response.json()["scope"] == expected, response.text
