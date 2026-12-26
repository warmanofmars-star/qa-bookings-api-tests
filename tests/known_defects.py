"""Плагин pytest: известные дефекты из tests/known_defects.yaml.

У записи два вида шаблонов (оба — строка или список регулярных выражений,
нужен хотя бы один вид):
- match    — первичная причина падения теста: текст исключения фазы call;
- contract — нарушения контракта, которые вызывает дефект (текст Violation:
  суть и строка запроса, без тела ответа).

На сборке, где дефект известен (версия из GET /api/info входит в builds),
тест из записи становится xfailed, только если выполнены ОБА условия:
a) первичная причина известна: совпал match записи этого теста, либо тест упал
   только на контракте и среди этих нарушений есть совпадение с contract записи
   этого теста;
b) КАЖДОЕ нарушение контракта, собранное в тесте, объяснено полем contract
   какой-либо записи, активной на этой сборке.
Не выполнено a) → failed «failure is different — investigate»; не выполнено b) →
failed «new contract violation next to known defect #N» со списком необъяснённых
нарушений; тест прошёл → failed «looks fixed»: issue пора закрыть, запись — удалить.
Исключение — запись с intermittent: true (дефект зависит от времени и срабатывает не в
каждом прогоне): прошедший тест остаётся passed, в сводке — «not reproduced». На
падения поле не влияет: a) и b) проверяются так же.
На других сборках запись не действует. Выключить реестр: --no-known-defects
или KNOWN_DEFECTS=off.

tests записи — node id: точный (с [параметрами]) — один случай; без параметров —
все параметры теста. Тест может быть в одной записи целиком, а отдельный его
параметр — точным id в другой.

Подключается из tests/conftest.py (pytest_plugins).
"""

import os
import re
import warnings
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest
import requests
import yaml

from config import BASE_URL
from tests.contract_check import FAILED_ON_CONTRACT, VIOLATIONS
from utils.contract import ContractViolation

REGISTRY_FILE = Path(__file__).resolve().parent / "known_defects.yaml"
REQUIRED_FIELDS = ("issue", "title", "url", "builds", "tests")
PATTERN_FIELDS = ("match", "contract")  # нужно хотя бы одно из них
# ANSI-коды цвета: при цветном терминале pytest подсвечивает ими diff в сообщении assert.
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")


class KnownDefectsWarning(pytest.PytestWarning):
    """Предупреждение о реестре: например, node id, которого нет среди тестов."""


@dataclass(frozen=True)
class Defect:
    """Запись реестра."""

    issue: int
    title: str
    url: str
    builds: tuple
    match: tuple  # шаблоны первичной причины; совпадение по любому из них
    contract: tuple  # шаблоны нарушений контракта, которые вызывает дефект
    tests: tuple
    intermittent: bool = False  # зависит от времени: прохождение теста — не «looks fixed»

    @property
    def reason(self):
        return f"known defect #{self.issue}: {self.title} ({self.url})"

    def matches(self, text):
        """Первичная причина падения (текст исключения) — этот дефект?"""
        return any(pattern.search(text) for pattern in self.match)

    def explains(self, violation):
        """Нарушение контракта вызвано этим дефектом?"""
        return any(pattern.search(str(violation)) for pattern in self.contract)

    def describe_patterns(self):
        return "\n".join(
            f"  {field}: {pattern.pattern}"
            for field in PATTERN_FIELDS
            for pattern in getattr(self, field)
        )


@dataclass(frozen=True)
class Verdict:
    """Решение реестра по тесту — для отчёта Allure (tests/allure_report.py)."""

    kind: str  # xfailed, unexpected, new, fixed или not reproduced — как в итоговой сводке
    defects: tuple
    text: str


# Есть только у тестов, исход которых разобрал реестр.
VERDICT = pytest.StashKey[Verdict]()


def compile_patterns(value, field, where):
    """match / contract — строка или непустой список строк; каждая — регулярное выражение."""
    patterns = [value] if isinstance(value, str) else value
    if not isinstance(patterns, list) or not patterns:
        raise pytest.UsageError(f"{where}: {field} must be a regex or a non-empty list of regexes")
    compiled = []
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            raise pytest.UsageError(f"{where}: every {field} item must be a non-empty string")
        try:
            compiled.append(re.compile(pattern))
        except re.error as error:
            raise pytest.UsageError(f"{where}: bad {field} regex {pattern!r}: {error}") from None
    return tuple(compiled)


def load_registry(path=None):
    """Читает реестр; ошибка формата — сразу UsageError: битый реестр хуже, чем никакой.

    path=None — tests/known_defects.yaml (REGISTRY_FILE читается в момент вызова).
    """
    path = path or REGISTRY_FILE
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(entries, list):
        raise pytest.UsageError(f"{path.name}: expected a list of defects")
    defects = []
    for number, entry in enumerate(entries, 1):
        where = f"{path.name}, entry {number}"
        if not isinstance(entry, dict):
            raise pytest.UsageError(f"{where}: expected a mapping with fields {REQUIRED_FIELDS}")
        missing = [field for field in REQUIRED_FIELDS if field not in entry]
        if missing:
            raise pytest.UsageError(f"{where}: missing fields {missing}")
        where = f"{where} (#{entry['issue']})"
        if not entry["builds"] or not entry["tests"]:
            raise pytest.UsageError(f"{where}: builds and tests must be filled")
        if not any(field in entry for field in PATTERN_FIELDS):
            raise pytest.UsageError(f"{where}: at least one of {list(PATTERN_FIELDS)} is required")
        intermittent = entry.get("intermittent", False)
        if not isinstance(intermittent, bool):
            raise pytest.UsageError(
                f"{where}: intermittent must be true or false, got {intermittent!r}"
            )
        patterns = {
            field: compile_patterns(entry[field], field, where) if field in entry else ()
            for field in PATTERN_FIELDS
        }
        defects.append(
            Defect(
                issue=entry["issue"],
                title=entry["title"],
                url=entry["url"],
                builds=tuple(str(build) for build in entry["builds"]),
                tests=tuple(entry["tests"]),
                intermittent=intermittent,
                **patterns,
            )
        )
    return defects


def fetch_build_version(base_url):
    """Версия сборки из GET /api/info; стенд недоступен — понятная причина остановки."""
    url = f"{base_url}/api/info"
    hint = "start the stand or run with --no-known-defects"
    try:
        response = requests.get(url, timeout=10)
    except requests.RequestException as error:
        pytest.exit(
            f"known defects: cannot get build version, {url} is unavailable "
            f"({type(error).__name__}); {hint}",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )
    version = response.json().get("version") if response.status_code == 200 else None
    if not version:
        pytest.exit(
            f"known defects: cannot get build version from {url} -> "
            f"{response.status_code} {response.text[:200]}; {hint}",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )
    return version


def base_id(node_id):
    """node id без [параметров]: tests/a.py::test_x[1-2] → tests/a.py::test_x."""
    return node_id.split("[", 1)[0]


def failure_text(call):
    """Текст для match — только первичная причина падения: исключение фазы call.

    Секции отчёта (в том числе «Contract violations») не используем: тест,
    упавший на СВОЕЙ проверке (например, утечка по BR-08), мог попутно собрать
    нарушение контракта известного дефекта — совпадение по секции спрятало бы
    новый дефект под старым номером.

    Берём сообщение исключения, а не отформатированный трейсбек: вид трейсбека
    зависит от --tb (префиксы «E   », исходный код теста). Цветовые ANSI-коды
    вырезаем: иначе шаблон зависел бы от того, цветной ли терминал.
    """
    if call.excinfo is None:
        return ""
    return ANSI_ESCAPE.sub("", str(call.excinfo.value))


def contract_failure(item, call):
    """Нарушения, на которых тест упал, если упал только на контракте, иначе [].

    Только на контракте — значит, исключение теста — это нарушения: явный
    assert_matches_openapi (ContractViolation) или отложенная проверка, когда
    все собственные проверки теста прошли (tests/contract_check.py).
    """
    if isinstance(call.excinfo.value, ContractViolation):
        return call.excinfo.value.violations
    if item.stash.get(FAILED_ON_CONTRACT, False):
        return item.stash[VIOLATIONS]
    return []


def unique(violations):
    """Без повторов (один ответ мог проверить и клиент, и явный assert), порядок сохранён."""
    return list({str(violation): violation for violation in violations}.values())


def failure_from_message(item, message):
    """longrepr, как у pytest.fail(pytrace=False): с ним сообщение видно и в -rf."""
    try:
        pytest.fail(message, pytrace=False)
    except pytest.fail.Exception:
        excinfo = pytest.ExceptionInfo.from_current()
    return item.repr_failure(excinfo)


class KnownDefectsPlugin:
    """Состояние на сессию: реестр, версия сборки, счётчики для итоговой сводки."""

    def __init__(self, config):
        self.config = config
        self.defects = load_registry()
        self.by_test = {}  # node id из реестра (точный или без параметров) → записи
        for defect in self.defects:
            for node_id in defect.tests:
                self.by_test.setdefault(node_id, []).append(defect)
        self.collected = set()
        self.version = None
        self.counts = {defect.issue: Counter() for defect in self.defects}
        self.attention = []  # (node id, пояснение) для сводки: unexpected, new и fixed
        self.not_reproduced = []  # то же для плавающих дефектов: не ошибка, сборка зелёная

    def defects_of(self, node_id):
        """Записи теста: по точному id и по id без параметров, без повторов."""
        found = [*self.by_test.get(node_id, ())]
        if base_id(node_id) != node_id:
            found += [d for d in self.by_test.get(base_id(node_id), ()) if d not in found]
        return found

    def active_defects(self, node_id):
        """Записи теста, которые действуют на текущей сборке."""
        if self.version is None:
            return []
        return [d for d in self.defects_of(node_id) if self.version in d.builds]

    def explained(self, violation):
        """Нарушение объяснено полем contract какой-либо записи, активной на этой сборке."""
        return any(self.version in d.builds and d.explains(violation) for d in self.defects)

    # --- целостность реестра -----------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items):
        # tryfirst: видим тесты до отбора по -k / -m — отобранные не считаются «пропавшими».
        self.collected.update(item.nodeid for item in items)

    def pytest_deselected(self, items):
        self.collected.update(item.nodeid for item in items)

    def fully_collected(self, path):
        """Собран ли файл целиком: он сам или его каталог передан в аргументах без «::»."""
        config = self.config
        base = (
            config.rootpath
            if config.args_source == pytest.Config.ArgsSource.TESTPATHS
            else config.invocation_params.dir
        )
        for arg in config.args:
            if "::" in arg:
                continue  # выбран отдельный тест: остальные тесты файла не собирались
            target = (base / arg).resolve()
            if path == target or target in path.parents:
                return True
        return False

    def pytest_collection_finish(self, session):
        # --lf / --sw пропускают файлы ещё при сборке — по такому запуску не судим.
        if self.config.getoption("lf", False) or self.config.getoption("stepwise", False):
            return
        # id без параметров есть, если собран хотя бы один параметр теста.
        collected_bases = {base_id(node_id) for node_id in self.collected}
        for node_id, defects in self.by_test.items():
            if node_id in self.collected or node_id in collected_bases:
                continue
            path = (self.config.rootpath / node_id.split("::")[0]).resolve()
            # Файла нет — запись точно протухла. Файл есть, но собран не целиком
            # (запуск части тестов) — судить нельзя, молчим.
            if not path.is_file() or self.fully_collected(path):
                issues = ", ".join(f"#{d.issue}" for d in defects)
                warnings.warn(
                    KnownDefectsWarning(
                        f"{REGISTRY_FILE.name}: {node_id} ({issues}) is not among "
                        f"collected tests — renamed or removed? Update the registry."
                    ),
                    stacklevel=1,
                )

    # --- версия сборки -----------------------------------------------------------------

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session):
        # Один запрос за сессию и только если реестр нужен: --collect-only
        # (GitHub Actions, без стенда) и запуски без тестов из реестра стенд не трогают.
        if session.config.option.collectonly:
            return
        if any(self.defects_of(item.nodeid) for item in session.items):
            self.version = fetch_build_version(BASE_URL)

    # --- исход теста -------------------------------------------------------------------

    # trylast: обёртка самая внутренняя, отчёт меняется раньше, чем его прочитают
    # остальные плагины (allure-pytest берёт статус из уже готового отчёта).
    @pytest.hookimpl(hookwrapper=True, trylast=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if report.when != "call":
            return  # падения setup / teardown — не дефект продукта, оставляем как есть
        defects = self.active_defects(item.nodeid)
        if not defects:
            return

        if report.passed:
            # Тест есть и в обычной записи — прохождение строгое, как у неё.
            strict = [d for d in defects if not d.intermittent]
            if not strict:
                self._not_reproduced(defects, item)
                return
            defects = strict
            messages = [
                f"#{d.issue} looks fixed on {self.version}: test passed — "
                f"close the issue and remove it from {REGISTRY_FILE.name}"
                for d in defects
            ]
            report.outcome = "failed"
            report.longrepr = failure_from_message(item, "\n".join(messages))
            self._count(defects, "fixed", item, messages)
            return

        if not report.failed:
            return  # skipped — сопоставлять нечего

        # a) Первичная причина известна? Нарушение контракта объясняет падение, только
        # если тест упал на нём самом, а не на своей проверке с нарушением в секции.
        text = failure_text(call)
        failed_on = contract_failure(item, call)
        known = [d for d in defects if d.matches(text) or any(d.explains(v) for v in failed_on)]
        if not known:
            messages = [
                f"expected known defect #{d.issue}, but the failure is different — investigate\n"
                f"{d.describe_patterns()}"
                for d in defects
            ]
            report.sections.append(("Known defects", "\n".join(messages)))
            self._count(defects, "unexpected", item, messages)
            return

        # b) Каждое нарушение контракта в тесте объяснено? Иначе новое нарушение рядом
        # с известным дефектом спряталось бы в xfailed.
        collected = [*item.stash.get(VIOLATIONS, []), *failed_on]
        unexplained = [v for v in unique(collected) if not self.explained(v)]
        if unexplained:
            issues = ", ".join(f"#{d.issue}" for d in known)
            listed = "\n".join(
                f"  {n}. {v.summary}\n     {v.request_line}" for n, v in enumerate(unexplained, 1)
            )
            message = (
                f"new contract violation next to known defect {issues} — investigate: "
                f"{len(unexplained)} violation(s) not explained by the contract patterns "
                f"of entries active on {self.version}\n{listed}"
            )
            report.sections.append(("Known defects", message))
            self._count(known, "new", item, [message])
            return

        report.outcome = "skipped"
        report.wasxfail = "; ".join(d.reason for d in known)
        item.stash[VERDICT] = Verdict("xfailed", tuple(known), report.wasxfail)
        for defect in known:
            self.counts[defect.issue]["xfailed"] += 1

    def _not_reproduced(self, defects, item):
        """Плавающий дефект не проявился: тест остаётся passed, но это видно в отчётах."""
        issues = ", ".join(f"#{d.issue}" for d in defects)
        text = f"known defect {issues} was not reproduced in this run on {self.version}"
        item.stash[VERDICT] = Verdict("not reproduced", tuple(defects), text)
        for defect in defects:
            self.counts[defect.issue]["not reproduced"] += 1
        self.not_reproduced.append((item.nodeid, f"{issues} not reproduced"))

    def _count(self, defects, kind, item, messages):
        item.stash[VERDICT] = Verdict(kind, tuple(defects), "\n".join(messages))
        for defect in defects:
            self.counts[defect.issue][kind] += 1
        self.attention.append((item.nodeid, messages[0].splitlines()[0]))

    # --- итоговая сводка ---------------------------------------------------------------

    def pytest_terminal_summary(self, terminalreporter):
        if self.version is None:
            return
        active = [d for d in self.defects if self.version in d.builds]
        if not active:
            terminalreporter.write_line(
                f"known defects: no entries for build {self.version}, registry not applied"
            )
            return
        terminalreporter.write_sep("=", f"known defects on {self.version}")
        terminalreporter.write_line(
            f"{'issue':<6} {'xfailed':>7} {'unexpected':>10} {'new':>3} {'fixed':>5} "
            f"{'not reproduced':>14}  title"
        )
        for defect in active:
            counts = self.counts[defect.issue]
            terminalreporter.write_line(
                f"{'#' + str(defect.issue):<6} {counts['xfailed']:>7} "
                f"{counts['unexpected']:>10} {counts['new']:>3} {counts['fixed']:>5} "
                f"{counts['not reproduced']:>14}  {defect.title}"
            )
        for node_id, message in self.attention:
            terminalreporter.write_line(f"  {node_id}: {message}", red=True)
        for node_id, message in self.not_reproduced:
            terminalreporter.write_line(f"  {node_id}: {message}", yellow=True)


def registry_disabled(config):
    return config.getoption("no_known_defects") or (
        os.getenv("KNOWN_DEFECTS", "").strip().lower() == "off"
    )


def pytest_addoption(parser):
    parser.addoption(
        "--no-known-defects",
        action="store_true",
        default=False,
        help="ignore tests/known_defects.yaml: every test reports its real outcome "
        "(same as KNOWN_DEFECTS=off)",
    )


def pytest_configure(config):
    if registry_disabled(config):
        return
    config.pluginmanager.register(KnownDefectsPlugin(config), "known-defects-registry")


def pytest_report_header(config):
    if registry_disabled(config):
        return f"known defects: off ({REGISTRY_FILE.name} is ignored)"
    return f"known defects: {REGISTRY_FILE.name} (build version from {BASE_URL}/api/info)"
