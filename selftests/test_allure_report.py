"""Отчёт Allure (tests/allure_report.py, utils/allure_http.py): без стенда и сети.

Каждый сценарий — запуск pytest (pytester) с --alluredir; проверяются файлы результатов.
Плагины подключает conftest.py в том же порядке, что и в tests/: от него зависит
порядок хуков allure-pytest и наших плагинов.
"""

import json
import re

import pytest

from data.requirements import RULES, rule_title
from scripts.scan_report_secrets import main as scan
from selftests.fakes import JWT
from tests import allure_report, known_defects
from utils.allure_http import format_body, truncate

RC, STABLE = "3.1.0-rc", "3.0.0"
BUILDS = {RC: "release-candidate", STABLE: "stable"}
CONFTEST = """
pytest_plugins = ["tests.contract_check", "tests.known_defects", "tests.allure_report"]
"""
REGISTRY = r"""
- issue: 1
  title: totalPrice is a string
  url: https://example.com/issues/1
  builds: ["3.1.0-rc"]
  contract: "at totalPrice: .* is not of type"
  tests:
    - test_sample_topic.py::test_known
    - test_sample_topic.py::test_known_and_new
    - test_sample_topic.py::test_different
    - test_sample_topic.py::test_fixed

- issue: 34
  title: one slot is booked twice
  url: https://example.com/issues/34
  builds: ["3.1.0-rc"]
  intermittent: true
  match: never
  tests:
    - test_sample_topic.py::test_race
"""
SAMPLE = """
import pytest
import requests

from api import http_client
from api.auth_api import AuthApi
from api.reports_api import ReportsApi
from selftests.fakes import JWT, STAND, booking_by_id, local_server, response
from utils.concurrency import run_together
from utils.contract import check_response


def get(**changes):
    check_response(booking_by_id(**changes), "/api/bookings/{id}", "get")


@pytest.mark.br("BR-04")
@pytest.mark.br("§8")
def test_passed():
    pass


def test_known():
    get(totalPrice="160.00")


def test_known_and_new():
    get(totalPrice="160.00", createdAt=None)


def test_different():
    raise KeyError("other cause")


def test_fixed():
    get()


def test_race():
    get()


def test_contract():
    get(totalPrice="160.00")


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("make, plain", [(lambda: 1, "x"), (object(), "y")], ids=["one", "two"])
def test_params(make, plain, number):
    pass


@pytest.fixture
def broken():
    assert False, "no stand"


def test_setup_fails(broken):
    pass


@pytest.fixture
def dirty():
    yield
    assert False, "not deleted"


def test_teardown_fails(dirty):
    pass


def test_login_fails(monkeypatch):
    fake = response(200, {"accessToken": JWT}, method="POST", path="/api/auth/login")
    monkeypatch.setattr(requests, "request", lambda *args, **kwargs: fake)
    credentials = {"email": "a@b.c", "password": "Login-pass-1"}
    session = AuthApi(STAND, check_contract=False).login(credentials).json()
    print("token", session["accessToken"], credentials)
    assert session == credentials, f"{session} Login-pass-1"


def test_network_error(monkeypatch):
    def refuse(method, url, **kwargs):
        raise requests.ConnectionError("connection refused")

    monkeypatch.setattr(requests, "request", refuse)
    http_client.send("GET", f"{STAND}/api/rooms?page=1")


def test_polling(monkeypatch):
    statuses = ["processing"] * 5 + ["ready"]
    monkeypatch.setattr(
        requests, "request", lambda *args, **kwargs: response(200, {"status": statuses.pop(0)})
    )
    ReportsApi(STAND, check_contract=False).wait_ready("r1", interval=0.001)


def test_together():
    with local_server() as server:
        api = AuthApi(server.url, check_contract=False)
        orders = [
            {"password": "Round-pass-1", "delay": 0.05, "body": {"accessToken": JWT}},
            {"password": "Round-pass-1", "delay": 0.05, "status": 409},
        ]
        run_together([api.register_call(order) for order in orders], "Round 1 of 5, attempt 1")


def test_together_network_error():
    with local_server() as server:
        api = AuthApi(server.url, check_contract=False)
        run_together([api.register_call(order) for order in ({"drop": True}, {"delay": 0.01})])
"""


@pytest.fixture
def run(pytester, monkeypatch):
    """Запуск SAMPLE с --alluredir на сборке build; результаты — {имя теста: результат}."""

    def run_pytest(*tests, build=RC, folder="results", args=()):
        pytester.makeconftest(CONFTEST)
        pytester.makepyfile(test_sample_topic=SAMPLE)
        registry = pytester.path / "known_defects.yaml"
        registry.write_text(REGISTRY, encoding="utf-8")
        monkeypatch.setattr(known_defects, "REGISTRY_FILE", registry)
        monkeypatch.setattr(known_defects, "fetch_build_version", lambda base_url: build)
        monkeypatch.setattr(
            allure_report, "fetch_build_info", lambda base_url: (build, BUILDS[build])
        )
        selected = [f"test_sample_topic.py::{test}" for test in tests]
        ignore = ("-W", "ignore::pytest.PytestAssertRewriteWarning")
        run_pytest.outcome = pytester.runpytest(f"--alluredir={folder}", *ignore, *args, *selected)
        run_pytest.folder = pytester.path / folder
        return {result["name"]: result for result in read(run_pytest.folder)}

    return run_pytest


def read(folder, kind="result"):
    return [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob(f"*-{kind}.json")]


def labels(result, name):
    return sorted(label["value"] for label in result["labels"] if label["name"] == name)


def attachments(run, item):
    return {
        attachment["name"]: (run.folder / attachment["source"]).read_text(encoding="utf-8")
        for attachment in item.get("attachments", [])
    }


# --- Известные дефекты и нарушения контракта ----------------------------------------------


def test_known_defect_is_skipped_with_reason_and_link(run):
    result = run("test_known")["test_known"]
    run.outcome.assert_outcomes(xfailed=1)
    assert result["status"] == "skipped"
    assert "known defect #1: totalPrice is a string" in result["statusDetails"]["message"]
    [link] = result["links"]
    assert (link["type"], link["url"]) == ("issue", "https://example.com/issues/1")
    assert "at totalPrice" in attachments(run, result)["Contract violations"]


@pytest.mark.parametrize(
    ("test", "text"),
    [
        ("test_different", "but the failure is different — investigate"),
        ("test_known_and_new", "new contract violation next to known defect #1"),
        ("test_fixed", "#1 looks fixed on 3.1.0-rc"),
    ],
)
def test_other_verdicts_are_failed_with_registry_text(run, test, text):
    result = run(test)[test]
    run.outcome.assert_outcomes(failed=1)
    assert result["status"] == "failed"
    assert text in result["statusDetails"]["message"]
    assert [link["url"] for link in result["links"]] == ["https://example.com/issues/1"]


def test_not_reproduced_defect_is_passed_with_step_and_link(run):
    result = run("test_race")["test_race"]
    run.outcome.assert_outcomes(passed=1)
    assert result["status"] == "passed"
    [step] = result["steps"]
    assert (step["name"], step["status"]) == (
        "Known defect #34 was not reproduced in this run on 3.1.0-rc",
        "passed",
    )
    [link] = result["links"]
    assert (link["type"], link["url"]) == ("issue", "https://example.com/issues/34")


def test_statuses_do_not_depend_on_plugin_order(run, pytester):
    # Плагины через -p регистрируются раньше allure-pytest, через conftest — позже.
    run("test_known")
    pytester.makeconftest("")
    names = ("contract_check", "known_defects", "allure_report")
    plugins = [arg for name in names for arg in ("-p", f"tests.{name}")]
    pytester.runpytest(
        *plugins, "--alluredir=early", "test_sample_topic.py::test_known"
    ).assert_outcomes(xfailed=1)
    [result] = read(pytester.path / "early")
    assert result["status"] == "skipped"
    assert result["links"] and result["historyId"]


def test_contract_violations_are_attached(run):
    result = run("test_contract")["test_contract"]
    assert result["status"] == "failed"
    assert "at totalPrice" in attachments(run, result)["Contract violations"]


# --- Подготовка, категории, окружение -----------------------------------------------------


def test_preparation_failures_are_broken(run):
    results = run("test_setup_fails", "test_teardown_fails")
    run.outcome.assert_outcomes(errors=2, passed=1)
    for name, phase in (("test_setup_fails", "Setup"), ("test_teardown_fails", "Teardown")):
        assert results[name]["status"] == "broken"
        assert results[name]["statusDetails"]["message"].startswith(f"{phase} failed: ")


def test_every_failure_has_one_category(run):
    results = run(args=["test_sample_topic.py"])
    categories = json.loads((run.folder / "categories.json").read_text(encoding="utf-8"))
    found = {}
    for name, result in results.items():
        if result["status"] == "passed":
            continue
        message = result["statusDetails"]["message"]
        found[name] = [
            category["name"]
            for category in categories
            if result["status"] in category["matchedStatuses"]
            and re.fullmatch(category["messageRegex"], message)
        ]
    assert found == {
        "test_known": ["Known defects"],
        "test_known_and_new": ["Contract violations"],
        "test_contract": ["Contract violations"],
        "test_different": ["Test failures"],
        "test_fixed": ["Test failures"],
        "test_login_fails": ["Test failures"],
        "test_setup_fails": ["Stand and preparation failures"],
        "test_teardown_fails": ["Stand and preparation failures"],
        "test_network_error": ["Stand and preparation failures"],
        "test_together_network_error": ["Stand and preparation failures"],
    }


def test_environment_keeps_both_builds_and_no_password(run, monkeypatch):
    monkeypatch.setattr(allure_report, "BASE_URL", "http://root:pass-1@stand.invalid:8080")
    run("test_passed", build=STABLE)
    run("test_passed", build=RC)
    text = (run.folder / "environment.properties").read_text(encoding="utf-8")
    assert "3.0.0.build=stable\n" in text and "3.1.0-rc.build=release-candidate\n" in text
    assert "3.0.0.url=http://stand.invalid:8080\n" in text
    assert "3.0.0.python=3." in text


# --- Группировка --------------------------------------------------------------------------


def test_labels(run):
    result = run("test_passed")["test_passed"]
    assert labels(result, "feature") == ["BR-04. No overlapping bookings", "§8. Authorization"]
    assert labels(result, "story") == ["Sample topic"]
    assert labels(result, "parentSuite") == ["3.1.0-rc (release-candidate)"]
    assert labels(result, "suite") == ["test_sample_topic.py"]
    assert labels(result, "subSuite") == []


def test_unknown_rule_stops_the_run(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile("import pytest\n@pytest.mark.br('BR-99')\ndef test_x(): pass")
    result = pytester.runpytest("--collect-only", "-W", "ignore")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    assert "unknown rule 'BR-99'" in result.stderr.str()


def test_every_rule_has_a_title():
    assert all(rule_title(rule) == f"{rule}. {title}" for rule, title in RULES.items())


# --- historyId и параметры ----------------------------------------------------------------

PASSING = ("test_passed", "test_known", "test_params")


def history(results):
    return {name: result["historyId"] for name, result in results.items()}


def test_history_id_is_stable_between_runs(run):
    # Функции и object() в параметрах SAMPLE создаются заново: адреса в памяти другие.
    first = history(run(*PASSING, folder="first"))
    second = history(run(*PASSING, folder="second"))
    assert first == second
    assert len(set(first.values())) == len(first) == 6


def test_two_builds_have_different_history_ids(run):
    rc = history(run(*PASSING, build=RC))
    run(*PASSING, build=STABLE)
    both = read(run.folder)  # обе сборки в одной папке
    assert len(both) == 12
    assert len({result["historyId"] for result in both}) == 12
    assert {r["historyId"] for r in both} > set(rc.values())


def test_function_parameter_is_shown_by_id(run):
    result = run("test_params")["test_params[one-1]"]
    shown = {parameter["name"]: parameter["value"] for parameter in result["parameters"]}
    assert shown == {"build": RC, "make": "one", "plain": "'x'", "number": "1"}
    files = [path.read_text(encoding="utf-8") for path in run.folder.glob("*-result.json")]
    assert not any(" at 0x" in text for text in files)


# --- Запросы ------------------------------------------------------------------------------


def test_request_step_and_masking_of_a_failed_login(run):
    result = run("test_login_fails")["test_login_fails"]
    assert result["status"] == "failed"
    [step] = result["steps"]
    assert step["name"] == "POST /api/auth/login → 200"
    files = attachments(run, step)
    assert files["Request"].startswith("POST http://stand.invalid/api/auth/login\n")
    assert '\n  "accessToken": "***"\n' in files["Response"]
    assert "token ***" in attachments(run, result)["stdout"]

    # На диске секретов нет, а консоль показывает исходный текст ошибки.
    content = b"".join(path.read_bytes() for path in run.folder.iterdir()).decode()
    assert "Login-pass-1" not in content and "eyJ" not in content
    assert scan([str(run.folder)]) == 0
    console = run.outcome.stdout.str()
    assert "Login-pass-1" in console and JWT in console


def test_network_error_is_visible(run):
    result = run("test_network_error")["test_network_error"]
    [step] = result["steps"]
    assert (step["name"], step["status"]) == ("GET /api/rooms → ConnectionError", "broken")
    files = attachments(run, step)
    assert "GET http://stand.invalid/api/rooms?page=1" in files["Request"]
    assert "connection refused" in files["Network error"]


def test_polling_is_one_step(run):
    result = run("test_polling")["test_polling"]
    [step] = result["steps"]
    assert step["name"].startswith("Wait until report r1 is ready: 6 request(s), ")
    [last] = step["steps"]
    assert '"status": "ready"' in attachments(run, last)["Response"]


def test_concurrent_round_is_one_step_with_masked_attachments(run):
    result = run("test_together")["test_together"]
    run.outcome.assert_outcomes(passed=1)
    [step] = result["steps"]
    assert step["name"] == "Round 1 of 5, attempt 1 → 201, 409 (no error.code)"
    assert step["stop"] - step["start"] >= 40
    files = attachments(run, step)
    assert list(files) == ["Request 1", "Response 1", "Request 2", "Response 2", "Timing"]
    assert "/api/auth/register" in files["Request 2"] and '"password": "***"' in files["Request 2"]
    assert files["Response 2"].startswith("409 ")
    assert "Request 2: sent at +" in files["Timing"] and "overlapped" in files["Timing"]
    content = b"".join(path.read_bytes() for path in run.folder.iterdir()).decode()
    assert "Round-pass-1" not in content and "eyJ" not in content
    assert scan([str(run.folder)]) == 0


def test_network_error_of_a_round_is_visible(run):
    result = run("test_together_network_error")["test_together_network_error"]
    [step] = result["steps"]
    assert (step["name"], step["status"]) == (
        "Concurrent requests → ConnectionError, 201",
        "broken",
    )
    files = attachments(run, step)
    assert "ConnectionError" in files["Error 1"] and files["Response 2"].startswith("201 ")


def test_without_alluredir_nothing_is_written(run, pytester):
    run("test_passed")
    before = {path.name for path in pytester.path.iterdir()}
    pytester.runpytest("test_sample_topic.py::test_passed", "-W", "ignore").assert_outcomes(
        passed=1
    )
    assert {path.name for path in pytester.path.iterdir()} == before


# --- Тело вложения ------------------------------------------------------------------------


def test_long_body_is_truncated_with_a_note():
    assert truncate("x" * 10, limit=10) == "x" * 10
    text = truncate("x" * 25, limit=10)
    assert text == "x" * 10 + "\n… [truncated: 15 of 25 characters removed]"


def test_token_is_masked_before_truncation():
    # Граница обрезки попадает внутрь токена: его начало не должно остаться.
    body = "x" * 9_990 + " " + JWT
    assert "eyJ" not in format_body(body, "text/plain")


def test_json_is_indented_and_csv_is_text():
    assert format_body(b'{"a":"\xd1\x91"}', "application/json; charset=utf-8") == '{\n  "a": "ё"\n}'
    assert format_body(b"id,name\r\n1,A\r\n", "text/csv") == "id,name\r\n1,A\r\n"
    assert format_body(b"{oops", "application/json") == "{oops"
