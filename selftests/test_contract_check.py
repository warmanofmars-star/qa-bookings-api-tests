"""Отложенная проверка контракта (tests/contract_check.py)."""

import pytest

from selftests.fakes import PLUGINS, booking_by_id
from utils.contract import ContractViolation, check_response

SAMPLE = """
from selftests.fakes import booking_by_id
from utils.contract import check_response


def get(**changes):
    check_response(booking_by_id(**changes), "/api/bookings/{id}", "get")


def test_with_violation():
    get(totalPrice="160.00")


def test_clean():
    get()


def test_own_check_fails():
    get(totalPrice="160.00")
    assert False, "own check"
"""


@pytest.fixture
def run(pytester):
    def run_pytest(*tests):
        pytester.makepyfile(test_sample=SAMPLE)
        args = [f"test_sample.py::{test}" for test in tests]
        return pytester.runpytest(*PLUGINS, "-rf", *args)

    return run_pytest


def test_violation_fails_passed_test(run):
    result = run("test_with_violation")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "1 contract violation(s); first: Contract GET /api/bookings/{id}: "
            "body does not match schema at totalPrice: '160.00' is not of type 'number'",
            "FAILED *test_with_violation - Failed: 1 contract violation(s)*",
        ]
    )


def test_violations_do_not_leak_into_next_test(run):
    result = run("test_with_violation", "test_clean")
    result.assert_outcomes(failed=1, passed=1)


def test_own_failure_stays_primary(run):
    result = run("test_own_check_fails")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*AssertionError: own check*", "*Captured Contract violations call*", "1 contract *"]
    )


def test_without_collecting_check_fails_at_once():
    # Вне теста под плагином (например, в отладочном скрипте) — как assert_matches_openapi.
    with pytest.raises(ContractViolation):
        check_response(booking_by_id(totalPrice="160.00"), "/api/bookings/{id}", "get")
