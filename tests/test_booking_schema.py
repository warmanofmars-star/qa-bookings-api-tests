import pytest

from data.builders import booking_payload
from utils.contract import assert_matches_openapi


@pytest.mark.br("BR-05")
def test_created_booking_matches_schema(user_bookings_api):
    response = user_bookings_api.create(booking_payload())
    assert response.status_code == 201, response.text
    # Тело 201 — схема Booking из openapi.yaml
    assert_matches_openapi(response, "/api/bookings", "post")


@pytest.mark.br("BR-05")
def test_booking_by_id_matches_schema(user_bookings_api, new_booking):
    response = user_bookings_api.get(new_booking["id"])
    assert response.status_code == 200, response.text
    # Тело 200 — схема Booking из openapi.yaml
    assert_matches_openapi(response, "/api/bookings/{id}", "get")
