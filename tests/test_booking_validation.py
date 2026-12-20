import pytest

from data.builders import booking_payload
from utils.assertions import assert_error


@pytest.mark.br("BR-11")
@pytest.mark.parametrize(
    "field, value",
    [
        pytest.param("roomNumber", 0, marks=pytest.mark.br("BR-01")),
        pytest.param("roomNumber", 51, marks=pytest.mark.br("BR-01")),
        pytest.param("guests", 3, marks=pytest.mark.br("BR-03")),
    ],
)
def test_invalid_field_is_rejected(
        user_bookings_api, bookings_to_delete, field, value
):
    payload = booking_payload()
    payload[field] = value
    response = user_bookings_api.create(payload)
    if response.status_code == 201:
        bookings_to_delete.append(response.json()["id"])
    # 400 + ErrorResponse + VALIDATION_ERROR + поле названо в details
    assert_error(response, 400, "VALIDATION_ERROR", fields=[field])


@pytest.mark.br("BR-02")
@pytest.mark.parametrize(
    "nights, expected_status",
    [(0, 400), (1, 201), (30, 201), (31, 400)],
)
def test_booking_length_boundaries(
        user_bookings_api, bookings_to_delete, nights, expected_status
):
    payload = booking_payload(nights=nights)
    response = user_bookings_api.create(payload)
    if response.status_code == 201:
        bookings_to_delete.append(response.json()["id"])
    assert response.status_code == expected_status, response.text
