"""Проверка контракта: все нарушения, группировка элементов массива, форматы."""

import pytest

from selftests.fakes import booking, booking_by_id, booking_page, response
from utils.assertions import assert_error
from utils.contract import ContractViolation, assert_matches_openapi, contract_violations

BY_ID = ("/api/bookings/{id}", "get")
LIST = ("/api/bookings", "get")


def problems(fake, path, method):
    return [violation.problem for violation in contract_violations(fake, path, method)]


def test_correct_response_has_no_violations():
    assert problems(booking_by_id(), *BY_ID) == []
    assert_matches_openapi(booking_by_id(), *BY_ID)  # не падает


def test_all_schema_errors_of_one_response_are_reported():
    fake = booking_by_id(totalPrice="160.00", nights=0, createdAt=None)
    expected = [
        "body does not match schema at <root>: 'createdAt' is a required property",
        "body does not match schema at nights: 0 is less than the minimum of 1",
        "body does not match schema at totalPrice: '160.00' is not of type 'number'",
    ]
    assert problems(fake, *BY_ID) == expected

    # Явная проверка падает сразу, но с перечнем всех нарушений.
    with pytest.raises(ContractViolation) as caught:
        assert_matches_openapi(fake, *BY_ID)
    assert [v.problem for v in caught.value.violations] == expected
    assert isinstance(caught.value, AssertionError)
    message = str(caught.value)
    assert message.startswith("Contract GET /api/bookings/{id}: 3 violations\n")
    assert all(problem in message for problem in expected)
    assert f"GET http://stand.invalid/api/bookings/{'a' * 24} -> 200" in message


def test_order_does_not_depend_on_field_order():
    fake = booking_by_id(totalPrice="160.00", nights=0, createdAt=None)
    # То же тело с полями в обратном порядке: порядок нарушений тот же.
    body = dict(reversed(list(booking(totalPrice="160.00", nights=0, createdAt=None).items())))
    reordered = response(200, body, path=f"/api/bookings/{'a' * 24}")
    assert problems(reordered, *BY_ID) == problems(fake, *BY_ID)


def test_same_error_of_array_items_is_grouped():
    items = [booking(createdAt=None), booking(createdAt=None), booking(createdAt=None)]
    assert problems(response(200, booking_page(items)), *LIST) == [
        "body does not match schema at items/*: 'createdAt' is a required property (3 items)"
    ]


def test_different_errors_of_array_items_are_not_merged():
    items = [
        booking(createdAt=None),
        booking(createdAt=None, updatedAt=None),
        booking(totalPrice="160.00"),
        booking(totalPrice="90.00"),
    ]
    assert problems(response(200, booking_page(items)), *LIST) == [
        "body does not match schema at items/*: 'createdAt' is a required property (2 items)",
        "body does not match schema at items/*: 'updatedAt' is a required property (1 item)",
        # Разные значения — разный текст ошибки: не одна и та же ошибка, не объединяем.
        "body does not match schema at items/*/totalPrice: '160.00' is not of type 'number' "
        "(1 item)",
        "body does not match schema at items/*/totalPrice: '90.00' is not of type 'number' "
        "(1 item)",
    ]


@pytest.mark.parametrize("value", ["2026-12-22", "2026-12-22 10:00:00", "yesterday"])
def test_invalid_date_time_is_a_violation(value):
    assert problems(booking_by_id(createdAt=value), *BY_ID) == [
        f"body does not match schema at createdAt: '{value}' is not a 'date-time'"
    ]


def test_invalid_date_is_a_violation():
    assert problems(booking_by_id(checkIn="2034-02-30"), *BY_ID) == [
        "body does not match schema at checkIn: '2034-02-30' is not a 'date'"
    ]


def test_undocumented_status_stops_the_check():
    fake = response(500, {"anything": True}, path=f"/api/bookings/{'a' * 24}")
    [problem] = problems(fake, *BY_ID)
    assert problem.startswith("status 500 is not documented. Documented: ")


def test_assert_error_lists_all_schema_errors():
    fake = response(400, {"message": "roomNumber must be an integer"}, method="POST")
    with pytest.raises(AssertionError) as caught:
        assert_error(fake, 400, "VALIDATION_ERROR")
    assert str(caught.value).startswith(
        "Body does not match ErrorResponse (2 error(s)):\n"
        "  - at <root>: 'error' is a required property\n"
        "  - at <root>: Additional properties are not allowed ('message' was unexpected)\n"
        "POST http://stand.invalid/api/bookings -> 400\n"
    )
