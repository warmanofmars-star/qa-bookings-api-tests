"""Плагин pytest: отложенная проверка контракта («сначала поведение, потом контракт»).

Клиенты записывают нарушения контракта в utils.contract, а не падают сразу.
Хуки ниже решают, что с ними делать: если проверки теста прошли — тест падает
с перечнем нарушений; если тест упал сам — его ошибка остаётся главной, а нарушения
идут в отчёт секцией «Contract violations». Так тест сначала говорит о нарушенном
правиле, и один дефект контракта не маскирует другой дефект (локализация).

Нарушения фаз setup и call тест сохраняет в item.stash: по ним реестр известных
дефектов (tests/known_defects.py) проверяет, что каждое нарушение объяснено.

Подключается из tests/conftest.py (pytest_plugins).
"""

import pytest

from utils import contract

# Нарушения контракта, собранные в фазах setup и call (список Violation).
VIOLATIONS = pytest.StashKey[list]()
# True — тест упал только из-за этих нарушений: собственные проверки теста прошли.
FAILED_ON_CONTRACT = pytest.StashKey[bool]()


def _add_violations_section(item, when, violations):
    if violations:
        item.add_report_section(when, "Contract violations", contract.format_violations(violations))


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    # Новый тест — пустой коллектор: нарушения прошлых тестов не протекают.
    contract.start_collecting()
    outcome = yield
    if outcome.excinfo is not None:
        # Фикстура упала: её ошибка главная, нарушения — отдельной секцией.
        _add_violations_section(item, "setup", contract.take_violations())


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    outcome = yield
    # Нарушения из фикстур (setup прошёл) и из самого теста.
    violations = contract.take_violations()
    item.stash[VIOLATIONS] = violations
    item.stash[FAILED_ON_CONTRACT] = bool(violations) and outcome.excinfo is None
    if not violations:
        return
    if outcome.excinfo is None:
        # Все проверки теста прошли, но контракт нарушен: тест FAILED.
        failure = pytest.fail.Exception(contract.format_violations(violations), pytrace=False)
        outcome.force_exception(failure)
    else:
        # Тест упал на своей проверке: она главная, контракт — дополнительной секцией.
        _add_violations_section(item, "call", violations)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    yield
    # Сбор завершается при любом исходе; нарушения из teardown фикстур — секцией.
    _add_violations_section(item, "teardown", contract.stop_collecting())
