"""BR-06: переходы статусов брони через PATCH /api/bookings/{id}/status.

Разрешены только pending → confirmed, pending → cancelled, confirmed → cancelled;
cancelled — конечный статус. Любой другой переход (в том числе в тот же статус) → 409.
"""

import pytest

from utils.assertions import assert_error

pytestmark = pytest.mark.br("BR-06")


def assert_status_in_storage(readback_api, booking_id, expected):
    """Повторный GET показывает ожидаемый статус брони.

    Чтение без проверки контракта: контракт GET охраняют отдельные тесты.
    """
    response = readback_api.get(booking_id)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == expected, response.text


# Кто делает переход: подтверждает admin, отменяет владелец (anna).
@pytest.mark.parametrize(
    "current, target, actor",
    [
        ("pending", "confirmed", "admin"),
        ("pending", "cancelled", "owner"),
        ("confirmed", "cancelled", "owner"),
    ],
    ids=["pending->confirmed", "pending->cancelled", "confirmed->cancelled"],
)
def test_allowed_status_transition(
    booking_in_status, user_bookings_api, admin_bookings_api, readback_api, current, target, actor
):
    booking = booking_in_status(current)
    api = admin_bookings_api if actor == "admin" else user_bookings_api

    response = api.change_status(booking["id"], target)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == target, response.text
    assert_status_in_storage(readback_api, booking["id"], target)


# От admin: у него есть права на все брони, поэтому 409 говорит
# именно о запрещённом переходе, а не о нехватке доступа.
FORBIDDEN = [
    ("pending", "pending"),
    ("confirmed", "pending"),
    ("confirmed", "confirmed"),
    ("cancelled", "pending"),
    ("cancelled", "confirmed"),
    ("cancelled", "cancelled"),
]


@pytest.mark.parametrize(
    "current, target", FORBIDDEN, ids=[f"{current}->{target}" for current, target in FORBIDDEN]
)
def test_forbidden_status_transition(
    booking_in_status, admin_bookings_api, readback_api, current, target
):
    booking = booking_in_status(current)

    response = admin_bookings_api.change_status(booking["id"], target)

    assert_error(response, 409, "INVALID_STATUS_TRANSITION")
    assert_status_in_storage(readback_api, booking["id"], current)


@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "body",
    [{"status": "archived"}, {}],
    ids=["unknown-status", "empty-body"],
)
def test_invalid_status_body_is_rejected(booking_in_status, admin_bookings_api, readback_api, body):
    booking = booking_in_status("pending")

    response = admin_bookings_api.change_status(booking["id"], body)

    assert_error(response, 400, "VALIDATION_ERROR", fields=["status"])
    assert_status_in_storage(readback_api, booking["id"], "pending")
