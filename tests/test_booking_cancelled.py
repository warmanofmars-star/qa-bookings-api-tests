"""BR-07: отменённую бронь нельзя изменить (PUT и PATCH → 409 BOOKING_CANCELLED).

Контрольные кейсы с тем же PATCH для pending и confirmed доказывают,
что 409 вызван статусом брони, а не форматом запроса.
"""

import pytest

from utils.assertions import assert_error

pytestmark = pytest.mark.br("BR-07")

NEW_NOTES = "Changed by autotest"


def replace_payload(booking, notes):
    """Полное валидное тело PUT на тот же слот брони, с другим notes."""
    fields = ("name", "email", "roomNumber", "checkIn", "checkOut", "guests")
    return {**{field: booking[field] for field in fields}, "notes": notes}


def get_booking(readback_api, booking_id):
    """Текущая бронь для проверки результата; без проверки контракта GET."""
    response = readback_api.get(booking_id)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("method", ["put", "patch"], ids=["PUT", "PATCH"])
def test_cancelled_booking_cannot_be_modified(
    booking_in_status, user_bookings_api, readback_api, method
):
    booking = booking_in_status("cancelled")
    before = get_booking(readback_api, booking["id"])

    if method == "put":
        response = user_bookings_api.replace(booking["id"], replace_payload(before, NEW_NOTES))
    else:
        response = user_bookings_api.update(booking["id"], {"notes": NEW_NOTES})

    assert_error(response, 409, "BOOKING_CANCELLED")
    # Бронь не изменилась целиком: notes прежний, статус cancelled, updatedAt тот же.
    after = get_booking(readback_api, booking["id"])
    assert after["status"] == "cancelled", after
    assert after["notes"] == before["notes"], after
    assert after == before


@pytest.mark.parametrize("status", ["pending", "confirmed"])
def test_active_booking_notes_can_be_patched(
    booking_in_status, user_bookings_api, readback_api, status
):
    booking = booking_in_status(status)

    response = user_bookings_api.update(booking["id"], {"notes": NEW_NOTES})

    assert response.status_code == 200, response.text
    assert response.json()["notes"] == NEW_NOTES, response.text
    after = get_booking(readback_api, booking["id"])
    assert after["notes"] == NEW_NOTES, after
    assert after["status"] == status, after
