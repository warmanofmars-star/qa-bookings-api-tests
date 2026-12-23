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
    ],
    ids=["no-patterns", "bad-regex", "empty-match", "missing-fields", "not-a-list"],
)
def test_broken_registry_stops_the_run(run, registry, error):
    result = run("test_fixed", registry=registry)
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert error in result.stderr.str()
