"""BR-08: пользователь видит только свои брони, admin — все; чужая бронь — это 404.

Коды ответов для каждой роли — в test_access_matrix.py; здесь проверяется
содержимое: что попадает в список и чем ответ на чужую бронь отличается
(не должен отличаться) от ответа на несуществующую.
"""

import uuid

import pytest

from data.builders import booking_payload
from utils.assertions import assert_error

pytestmark = pytest.mark.br("BR-08")


def current_user_id(auth_api, token):
    """id пользователя токена из GET /api/auth/me."""
    response = auth_api.me(token)
    assert response.status_code == 200, response.text
    return response.json()["id"]


def create(api, payload=None):
    """Создаёт бронь; уборку обеспечивает реестр клиента."""
    response = api.create(payload or booking_payload())
    assert response.status_code == 201, response.text
    return response.json()


def test_user_list_contains_only_own_bookings(
    auth_api, user_token, user_bookings_api, other_user_bookings_api
):
    anna_id = current_user_id(auth_api, user_token)
    own = create(user_bookings_api)
    foreign = create(other_user_bookings_api)

    # Сортировка по умолчанию -createdAt: только что созданная бронь — на первой странице.
    response = user_bookings_api.list(limit=100)

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    ids = [item["id"] for item in items]
    assert own["id"] in ids, f"Own booking is missing from the list: {ids}"
    assert foreign["id"] not in ids, "Someone else's booking is in the list"
    strangers = [item["id"] for item in items if item["ownerId"] != anna_id]
    assert not strangers, f"Bookings of other owners in anna's list: {strangers}"


def test_name_filter_respects_owner(user_bookings_api, admin_bookings_api, other_user_bookings_api):
    name = f"Access {uuid.uuid4().hex[:12]}"
    booking = create(user_bookings_api, {**booking_payload(), "name": name})

    admin_response = admin_bookings_api.list(name=name)
    other_response = other_user_bookings_api.list(name=name)

    assert admin_response.status_code == 200, admin_response.text
    admin_ids = [item["id"] for item in admin_response.json()["items"]]
    assert admin_ids == [booking["id"]], f"Admin must find exactly this booking: {admin_ids}"

    assert other_response.status_code == 200, other_response.text
    assert other_response.json()["items"] == [], other_response.text
    assert other_response.json()["total"] == 0, other_response.text


def error_without_id(response, booking_id):
    """error из ответа, где сам id в сообщении заменён на <id>: остальное сравнимо."""
    error = dict(response.json()["error"])
    error["message"] = error["message"].replace(booking_id, "<id>")
    return error


def test_foreign_booking_looks_like_missing_one(new_booking, other_user_bookings_api):
    # Случайный валидный id (24 hex): такой брони практически наверняка нет.
    missing_id = uuid.uuid4().hex[:24]

    foreign = other_user_bookings_api.get(new_booking["id"])
    missing = other_user_bookings_api.get(missing_id)

    assert_error(foreign, 404, "NOT_FOUND")
    assert_error(missing, 404, "NOT_FOUND")
    assert error_without_id(foreign, new_booking["id"]) == error_without_id(missing, missing_id), (
        f"Response reveals that the booking exists:\n{foreign.text}\n{missing.text}"
    )
