import pytest

from data.builders import booking_payload


@pytest.mark.br("BR-05")
def test_created_booking_is_saved_in_db(user_bookings_api, bookings_db):
    payload = booking_payload(nights=2)
    response = user_bookings_api.create(payload)
    assert response.status_code == 201, response.text
    booking = response.json()

    document = bookings_db.find_by_id(booking["id"])
    assert document is not None, f"Booking {booking['id']} is not in MongoDB"
    for field in payload:
        assert document[field] == payload[field], field
    assert document["status"] == "pending"
    assert document["nights"] == 2
    assert document["totalPrice"] == 2 * 80
    assert str(document["ownerId"]) == booking["ownerId"]


@pytest.mark.br("BR-09")
def test_deleted_booking_is_removed_from_db(new_booking, admin_bookings_api, bookings_db):
    booking_id = new_booking["id"]
    # Предусловие: документ есть — значит, смотрим в базу нужной сборки.
    assert bookings_db.find_by_id(booking_id) is not None, (
        f"Booking {booking_id} is not in MongoDB before DELETE"
    )

    response = admin_bookings_api.delete(booking_id)

    assert response.status_code == 204, response.text
    # BR-09: удаление физическое — документа в базе нет, а не пометка deleted.
    document = bookings_db.find_by_id(booking_id)
    assert document is None, (
        f"Booking {booking_id} is still in MongoDB after DELETE -> 204: {document}"
    )
