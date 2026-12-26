import pytest

from data.builders import booking_payload, booking_payload_at, rooms_slot, shift_date
from data.rooms import CATEGORIES, expected_price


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


# --- Изменения (PATCH, PUT) -------------------------------------------------------------

# updatedAt меняет сервер при каждом изменении: значение не сравниваем, только тип.
SERVER_TIME = "updatedAt"


def shown(document, field):
    if field not in document:
        return "no such field"
    return f"{document[field]!r} ({type(document[field]).__name__})"


def same(expected, actual, field):
    """Равны и значение, и тип: в Python 5 == 5.0 == True, а в базе это разные типы.

    totalPrice в контракте — number: 160 и 160.0 одинаково верны, строка — нет.
    """
    if field == SERVER_TIME:
        return type(expected) is type(actual)
    numbers = {int, float}
    if field == "totalPrice" and {type(expected), type(actual)} <= numbers:
        return expected == actual
    return type(expected) is type(actual) and expected == actual


def assert_document(bookings_db, before, changes, request):
    """Документ — как before, но с changes; каждое отличие — строка сообщения."""
    actual = bookings_db.find_by_id(before["_id"])
    assert actual is not None, f"Booking {before['_id']} is not in MongoDB after {request}"
    expected = {**before, **changes}
    problems = [
        f"  {field}: expected {shown(expected, field)}, got {shown(actual, field)}"
        for field in sorted(expected.keys() | actual.keys())
        if field not in expected
        or field not in actual
        or not same(expected[field], actual[field], field)
    ]
    if problems:
        # raise, а не assert: pytest сдвигает строки сообщения assert, а его читает реестр.
        title = (
            f"MongoDB document {before['_id']} after {request} has {len(problems)} wrong field(s):"
        )
        raise AssertionError("\n".join([title, *problems]))


@pytest.fixture
def stored(user_bookings_api, bookings_db):
    """Бронь anna: standard, 3 ночи, 1 гость. (документ, номер deluxe, свободный на её даты)."""
    standard, deluxe = CATEGORIES["standard"].rooms[0], CATEGORIES["deluxe"].rooms[0]
    payload = booking_payload_at(standard, *rooms_slot([standard, deluxe], nights=3))
    response = user_bookings_api.create({**payload, "notes": "Before"})
    assert response.status_code == 201, f"Cannot prepare a booking: {response.text}"
    return bookings_db.find_by_id(response.json()["id"]), deluxe


# Поле → (новое значение из документа и номера deluxe; ночей после изменения).
PATCHES = {
    "name": (lambda doc, deluxe: "Autotest Changed", 3),
    "email": (lambda doc, deluxe: "changed@autotest.qa", 3),
    "roomNumber": (lambda doc, deluxe: deluxe, 3),
    "checkIn": (lambda doc, deluxe: shift_date(doc["checkIn"], 1), 2),
    "checkOut": (lambda doc, deluxe: shift_date(doc["checkOut"], 1), 4),
    "guests": (lambda doc, deluxe: 2, 3),
    "notes": (lambda doc, deluxe: "After", 3),
}


@pytest.mark.br("§4")
@pytest.mark.br("BR-05")
@pytest.mark.parametrize("field", PATCHES)
def test_patched_field_is_saved_in_db(user_bookings_api, bookings_db, stored, field):
    before, deluxe = stored
    make_value, nights = PATCHES[field]
    changes = {field: make_value(before, deluxe)}
    assert changes[field] != before[field], "The test must change the field"

    response = user_bookings_api.update(str(before["_id"]), changes)

    assert response.status_code == 200, response.text
    room = changes.get("roomNumber", before["roomNumber"])
    calculated = {"nights": nights, "totalPrice": expected_price(room, nights)}
    assert_document(bookings_db, before, {**changes, **calculated}, f"PATCH {field}")


@pytest.mark.br("§4")
@pytest.mark.br("BR-05")
def test_put_is_saved_in_db(user_bookings_api, bookings_db, stored):
    """PUT меняет сразу все поля, которые передаёт клиент."""
    before, deluxe = stored
    payload = {
        "name": "Autotest Replaced",
        "email": "replaced@autotest.qa",
        "roomNumber": deluxe,
        "checkIn": shift_date(before["checkIn"], 1),
        "checkOut": shift_date(before["checkOut"], 3),
        "guests": 3,
        "notes": "Replaced",
    }

    response = user_bookings_api.replace(str(before["_id"]), payload)

    assert response.status_code == 200, response.text
    calculated = {"nights": 5, "totalPrice": expected_price(deluxe, 5)}
    assert_document(bookings_db, before, {**payload, **calculated}, "PUT")
