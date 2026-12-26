"""Реестр известных дефектов: когда падение — xfailed, а когда — failed с пояснением.

Каждый сценарий — отдельный запуск pytest (pytester) на временных тестах и реестре.
Версию сборки подменяем: стенд и сеть не нужны.
"""

import textwrap

import pytest

from selftests.fakes import PLUGINS
from tests import known_defects

BUILD = "3.1.0-rc"

# Тестовые «дефекты»: #1 даёт нарушение контракта totalPrice, #12 — утечку (404 → 200).
# test_leak_cases входит в #12 целиком (id без параметров), а его параметр price — ещё
# и точным id в #1.
REGISTRY = r"""
- issue: 1
  title: totalPrice is a string
  url: https://example.com/issues/1
  builds: ["3.1.0-rc"]
  contract: |-
    Contract GET /api/bookings/\{id\}: body does not match schema at totalPrice: .* is not of type
  tests:
    - test_sample.py::test_price_contract
    - test_sample.py::test_price_and_more
    - test_sample.py::test_fixed
    - test_sample.py::test_other_failure
    - test_sample.py::test_own_check_fails
    - test_sample.py::test_leak_cases[price]

- issue: 12
  title: foreign booking is readable
  url: https://example.com/issues/12
  builds: ["3.1.0-rc"]
  match: Expected status 404, got 200
  tests:
    - test_sample.py::test_leak
    - test_sample.py::test_leak_cases
"""

# Тесты-образцы: ответы поддельные (selftests/fakes.py), проверка контракта отложенная.
SAMPLE = """
import pytest

from selftests.fakes import booking_by_id
from utils.concurrency import ConcurrencyNotMeasured
from utils.contract import check_response


def get(**changes):
    check_response(booking_by_id(**changes), "/api/bookings/{id}", "get")


def test_price_contract():
    get(totalPrice="160.00")


def test_price_and_more():
    get(totalPrice="160.00", createdAt=None)


def test_fixed():
    get()


def test_other_failure():
    get()
    assert False, "Expected status 201, got 500"


def test_own_check_fails():
    get(totalPrice="160.00")
    assert False, "Expected status 404, got 200"


def test_leak():
    get(totalPrice="160.00")
    assert False, "Expected status 404, got 200"


def test_not_measured():
    raise ConcurrencyNotMeasured("Concurrency is not measured")


def test_login_defect():
    assert False, "Expected status 400, got 401"


def test_login_fixed():
    pass


@pytest.mark.parametrize("case", ["first", "second", "other", "fixed", "price"])
def test_leak_cases(case):
    if case == "fixed":
        get()
        return
    get(totalPrice="160.00")
    if case == "other":
        assert False, "Expected status 201, got 500"
    if case != "price":
        assert False, "Expected status 404, got 200"
"""


@pytest.fixture
def run(pytester, monkeypatch):
    """Запускает pytest на SAMPLE с реестром registry на сборке build."""

    def run_pytest(*tests, registry=REGISTRY, build=BUILD):
        pytester.makepyfile(test_sample=SAMPLE)
        registry_file = pytester.path / "known_defects.yaml"
        registry_file.write_text(textwrap.dedent(registry), encoding="utf-8")
        monkeypatch.setattr(known_defects, "REGISTRY_FILE", registry_file)
        monkeypatch.setattr(known_defects, "fetch_build_version", lambda base_url: build)
        # Без тестов — файл целиком (как обычный запуск: проверка целостности реестра).
        args = [f"test_sample.py::{test}" for test in tests] or ["test_sample.py"]
        return pytester.runpytest(*PLUGINS, "-p", "tests.known_defects", "-rxXf", *args)

    return run_pytest


def test_known_contract_violation_is_xfailed(run):
    result = run("test_price_contract")
    result.assert_outcomes(xfailed=1)
    result.stdout.fnmatch_lines(["XFAIL *test_price_contract - known defect #1: *"])


def test_known_cause_with_known_violation_in_section_is_xfailed(run):
    # #12 объясняет причину (match), нарушение в секции объясняет запись #1, хотя
    # test_leak в ней не указан: условие b) — любая активная запись.
    result = run("test_leak")
    result.assert_outcomes(xfailed=1)
    result.stdout.fnmatch_lines(["XFAIL *test_leak - known defect #12: *"])


def test_different_failure_stays_failed(run):
    result = run("test_other_failure")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*expected known defect #1, but the failure is different — investigate*"]
    )


def test_passed_registered_test_looks_fixed(run):
    result = run("test_fixed")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["#1 looks fixed on 3.1.0-rc: test passed — close the issue *"])


def test_new_violation_next_to_known_defect_fails(run):
    result = run("test_price_and_more")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*new contract violation next to known defect #1 — investigate: 1 violation(s) *",
            "  1. Contract GET /api/bookings/{id}: body does not match schema at <root>: "
            "'createdAt' is a required property",
        ]
    )
    # Известное нарушение (totalPrice) — не в списке необъяснённых.
    section = result.stdout.str().split(" Known defects ")[1].split(" known defects on ")[0]
    assert "totalPrice" not in section


def test_known_violation_does_not_explain_own_check_failure(run):
    # Тест упал на СВОЕЙ проверке; нарушение #1 только в секции — причина не объяснена.
    result = run("test_own_check_fails")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*expected known defect #1, but the failure is different — investigate*"]
    )


def test_id_without_params_covers_every_param(run):
    result = run("test_leak_cases[first]", "test_leak_cases[second]")
    result.assert_outcomes(xfailed=2)
    result.stdout.fnmatch_lines(
        [
            "XFAIL *test_leak_cases[[]first[]] - known defect #12: *",
            "XFAIL *test_leak_cases[[]second[]] - known defect #12: *",
        ]
    )


def test_param_with_other_cause_stays_failed(run):
    result = run("test_leak_cases[first]", "test_leak_cases[other]")
    result.assert_outcomes(xfailed=1, failed=1)
    result.stdout.fnmatch_lines(
        [
            "*expected known defect #12, but the failure is different — investigate*",
            "  test_sample.py::test_leak_cases[[]other[]]: expected known defect #12, *",
        ]
    )


def test_passed_param_looks_fixed(run):
    result = run("test_leak_cases[fixed]")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["#12 looks fixed on 3.1.0-rc: test passed — close the issue *"])


def test_exact_param_id_works_next_to_whole_test_entry(run):
    # price — в #12 целиком и в #1 точным id; падает только на контракте — это #1.
    result = run("test_leak_cases[price]")
    result.assert_outcomes(xfailed=1)
    result.stdout.fnmatch_lines(["XFAIL *test_leak_cases[[]price[]] - known defect #1: *"])
    assert "known defect #12" not in result.stdout.str()


def test_unknown_registry_ids_are_reported(run):
    registry = REGISTRY + textwrap.dedent(
        """
        - issue: 30
          title: stale entries
          url: https://example.com/issues/30
          builds: ["3.1.0-rc"]
          match: never
          tests:
            - test_sample.py::test_missing
            - test_sample.py::test_leak_cases[missing]
        """
    )
    result = run(registry=registry)
    output = result.stdout.str()
    for node_id in ("test_sample.py::test_missing", "test_sample.py::test_leak_cases[missing]"):
        assert f"{node_id} (#30) is not among collected tests" in output, output
    # Собранные тесты, целиком и точным id, предупреждений не дают.
    assert "test_sample.py::test_leak_cases (#12) is not among" not in output
    assert "test_sample.py::test_leak_cases[price] (#1) is not among" not in output


def test_registry_is_not_applied_to_other_builds(run):
    result = run("test_price_contract", "test_fixed", build="3.0.0")
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["known defects: no entries for build 3.0.0, registry not applied"])


# --- Плавающие дефекты: intermittent -------------------------------------------------

INTERMITTENT = r"""
- issue: 34
  title: one slot is booked twice
  url: https://example.com/issues/34
  builds: ["3.1.0-rc"]
  intermittent: true
  match: Expected status 404, got 200
  tests:
    - test_sample.py::test_leak
    - test_sample.py::test_fixed
    - test_sample.py::test_other_failure
    - test_sample.py::test_not_measured
    - test_sample.py::test_price_contract

- issue: 1
  title: totalPrice is a string
  url: https://example.com/issues/1
  builds: ["3.1.0-rc"]
  contract: "at totalPrice: .* is not of type"
  tests:
    - test_sample.py::test_price_and_more
"""


def test_passed_intermittent_is_not_reproduced(run):
    result = run("test_fixed", registry=INTERMITTENT)
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(
        [
            "issue *xfailed *unexpected *new *fixed *not reproduced *title",
            "#34 * 0 * 0 * 0 * 0 * 1  one slot is booked twice",
            "  test_sample.py::test_fixed: #34 not reproduced",
        ]
    )
    assert "looks fixed" not in result.stdout.str()


def test_intermittent_with_known_cause_is_xfailed(run):
    result = run("test_leak", registry=INTERMITTENT)
    result.assert_outcomes(xfailed=1)
    result.stdout.fnmatch_lines(
        [
            "#34 * 1 * 0 * 0 * 0 * 0  one slot is booked twice",
            "XFAIL *test_leak - known defect #34: *",
        ]
    )


@pytest.mark.parametrize(
    "test",
    ["test_other_failure", "test_not_measured", "test_price_contract"],
    ids=["other-cause", "measurement-error", "contract-only"],
)
def test_intermittent_with_other_cause_stays_failed(run, test):
    result = run(test, registry=INTERMITTENT)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*expected known defect #34, but the failure is different — investigate*"]
    )


def test_intermittent_with_new_violation_stays_failed(run):
    # Причина #34 известна, но нарушение контракта не объясняет ни одна запись.
    registry = INTERMITTENT.replace("at totalPrice", "at otherField")
    result = run("test_leak", registry=registry)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*new contract violation next to known defect #34 — *"])


@pytest.mark.parametrize("value", ["", "intermittent: false"], ids=["absent", "false"])
def test_passed_ordinary_entry_still_looks_fixed(run, value):
    registry = INTERMITTENT.replace("intermittent: true", value)
    result = run("test_fixed", registry=registry)
    result.assert_outcomes(failed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["#34 looks fixed on 3.1.0-rc: test passed — close the issue *"])


def test_passed_test_of_both_kinds_looks_fixed(run):
    # Тест в обычной и в плавающей записи: обычная остаётся строгой.
    registry = INTERMITTENT.replace("test_price_and_more", "test_fixed")
    result = run("test_fixed", registry=registry)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["#1 looks fixed on 3.1.0-rc: test passed — close the issue *"])
    assert "#34 looks fixed" not in result.stdout.str()


def test_only_races_are_intermittent_in_the_registry():
    entries = known_defects.load_registry()
    assert [entry.issue for entry in entries if entry.intermittent] == [34, 35, 36]


@pytest.mark.parametrize(
    ("registry", "error"),
    [
        (
            "- {issue: 1, title: t, url: u, builds: [x], tests: [test_sample.py::test_fixed]}",
            "at least one of ['match', 'contract'] is required",
        ),
        (
            "- {issue: 1, title: t, url: u, builds: [x], tests: [a], contract: '('}",
            "bad contract regex '('",
        ),
        (
            "- {issue: 1, title: t, url: u, builds: [x], tests: [a], match: []}",
            "match must be a regex or a non-empty list of regexes",
        ),
        ("- {issue: 1, title: t, url: u, match: x}", "missing fields ['builds', 'tests']"),
        ("issue: 1", "expected a list of defects"),
        (
            "- {issue: 1, title: t, url: u, builds: [x], tests: [a], match: x, "
            "intermittent: 'yes'}",
            "(#1): intermittent must be true or false, got 'yes'",
        ),
        (
            "- {issue: 1, title: t, url: u, builds: [x], tests: [a], match: x, intermittent: }",
            "intermittent must be true or false, got None",
        ),
    ],
    ids=[
        "no-patterns",
        "bad-regex",
        "empty-match",
        "missing-fields",
        "not-a-list",
        "text-intermittent",
        "empty-intermittent",
    ],
)
def test_broken_registry_stops_the_run(run, registry, error):
    result = run("test_fixed", registry=registry)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert error in result.stderr.str()


# Запись на две сборки (как #26: 3.0.0 и 3.1.0-rc) рядом с записями только для rc.
BOTH_BUILDS = REGISTRY + textwrap.dedent(
    """
    - issue: 26
      title: login answers 401 instead of 400
      url: https://example.com/issues/26
      builds: ["3.0.0", "3.1.0-rc"]
      match: Expected status 400, got 401
      tests:
        - test_sample.py::test_login_defect
        - test_sample.py::test_login_fixed
    """
)


@pytest.mark.parametrize("build", ["3.0.0", "3.1.0-rc"])
def test_entry_for_two_builds_is_applied_on_each(run, build):
    result = run("test_login_defect", registry=BOTH_BUILDS, build=build)
    result.assert_outcomes(xfailed=1)
    # Сводка реестра печатается раньше короткой сводки pytest.
    result.stdout.fnmatch_lines(
        [f"*known defects on {build}*", "#26 * 1 * 0 * 0 * 0  login answers 401 instead of 400"]
    )
    result.stdout.fnmatch_lines(["XFAIL *test_login_defect - known defect #26: *"])


def test_stable_build_applies_only_its_entries(run):
    # На 3.0.0 действует только #26: тест записи #1 (только rc) — обычный исход.
    result = run("test_login_defect", "test_price_contract", registry=BOTH_BUILDS, build="3.0.0")
    result.assert_outcomes(xfailed=1, failed=1)
    output = result.stdout.str()
    summary = output.split(" known defects on 3.0.0 ")[1]
    assert "#26" in summary and "#1 " not in summary and "#12" not in summary, summary
    assert "known defect #1" not in output


def test_entry_for_two_builds_looks_fixed_on_stable(run):
    result = run("test_login_fixed", registry=BOTH_BUILDS, build="3.0.0")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["#26 looks fixed on 3.0.0: test passed — close the issue *"])


def test_build_outside_every_entry_is_not_applied(run):
    result = run("test_login_defect", registry=BOTH_BUILDS, build="3.2.0")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["known defects: no entries for build 3.2.0, registry not applied"])


# --- Шаблон настоящей записи #26 (tests/known_defects.yaml) ---------------------------

LOGIN = "POST http://localhost:8080/api/auth/login"
INVALID = (
    '{"error":{"code":"INVALID_CREDENTIALS",'
    '"message":"Email or password is incorrect","details":[]}}'
)


def failure(expected, request_line, status, body):
    """Текст падения assert_error, как его видит реестр."""
    return (
        f"Expected status {expected}.\n{request_line} -> {status}\n"
        f"Body: {body}\nassert {status} == {expected}"
    )


def entry_26():
    return next(d for d in known_defects.load_registry() if d.issue == 26)


@pytest.mark.parametrize(
    "text",
    [
        failure(400, LOGIN, 401, INVALID),
        failure(400, "POST http://api:3000/api/auth/login", 401, INVALID.replace(":", ": ")),
    ],
    ids=["compact", "spaced-json"],
)
def test_entry_26_matches_its_failure(text):
    assert entry_26().matches(text)


@pytest.mark.parametrize(
    "text",
    [
        failure(400, LOGIN, 403, INVALID.replace("INVALID_CREDENTIALS", "FORBIDDEN")),
        failure(400, LOGIN, 403, INVALID),
        failure(400, LOGIN, 401, INVALID.replace("INVALID_CREDENTIALS", "UNAUTHORIZED")),
        failure(400, LOGIN, 401, INVALID.replace("INVALID_CREDENTIALS", "INVALID_CREDENTIALS_X")),
        failure(400, "POST http://localhost:8080/api/auth/register", 401, INVALID),
        failure(400, "GET http://localhost:8080/api/auth/login", 401, INVALID),
        failure(409, LOGIN, 401, INVALID),
        f"Fields ['email'] are not in error.details (got []).\n{LOGIN} -> 400\nBody: {INVALID}",
    ],
    ids=[
        "403",
        "403-same-code",
        "other-code",
        "longer-code",
        "register",
        "get",
        "expected-409",
        "400",
    ],
)
def test_entry_26_does_not_match_other_failures(text):
    assert not entry_26().matches(text)
