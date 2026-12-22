"""Плагин pytest: известные дефекты из tests/known_defects.yaml.

На сборке, где дефект известен (версия из GET /api/info входит в builds):
- тест из записи упал, и первичная причина (текст исключения фазы call) совпала
  с одним из шаблонов match → xfailed с номером issue;
- упал, но не совпал → остаётся failed с пояснением «failure is different»;
- прошёл → failed «looks fixed»: issue пора закрыть, запись — удалить.
На других сборках запись не действует. Выключить реестр: --no-known-defects
или KNOWN_DEFECTS=off.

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

REGISTRY_FILE = Path(__file__).resolve().parent / "known_defects.yaml"
REQUIRED_FIELDS = ("issue", "title", "url", "builds", "match", "tests")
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
    match: tuple  # скомпилированные шаблоны; совпадение по любому из них
    tests: tuple

    @property
    def reason(self):
        return f"known defect #{self.issue}: {self.title} ({self.url})"

    def matches(self, text):
        return any(pattern.search(text) for pattern in self.match)

    def describe_match(self):
        return "\n".join(f"  match: {pattern.pattern}" for pattern in self.match)


def compile_match(value, where):
    """match — строка или непустой список строк; каждая — регулярное выражение."""
    patterns = [value] if isinstance(value, str) else value
    if not isinstance(patterns, list) or not patterns:
        raise pytest.UsageError(f"{where}: match must be a regex or a non-empty list of regexes")
    compiled = []
    for pattern in patterns:
        if not isinstance(pattern, str) or not pattern:
            raise pytest.UsageError(f"{where}: every match item must be a non-empty string")
        try:
            compiled.append(re.compile(pattern))
        except re.error as error:
            raise pytest.UsageError(f"{where}: bad match regex {pattern!r}: {error}") from None
    return tuple(compiled)


def load_registry(path=REGISTRY_FILE):
    """Читает реестр; ошибка формата — сразу UsageError: битый реестр хуже, чем никакой."""
    entries = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(entries, list):
        raise pytest.UsageError(f"{path.name}: expected a list of defects")
    defects = []
    for number, entry in enumerate(entries, 1):
        where = f"{path.name}, entry {number}"
        missing = [field for field in REQUIRED_FIELDS if field not in (entry or {})]
        if missing:
            raise pytest.UsageError(f"{where}: missing fields {missing}")
        if not entry["builds"] or not entry["tests"]:
            raise pytest.UsageError(f"{where} (#{entry['issue']}): builds and tests must be filled")
        match = compile_match(entry["match"], f"{where} (#{entry['issue']})")
        defects.append(
            Defect(
                issue=entry["issue"],
                title=entry["title"],
                url=entry["url"],
                builds=tuple(str(build) for build in entry["builds"]),
                match=match,
                tests=tuple(entry["tests"]),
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


def failure_text(call):
    """Текст для match — только первичная причина падения: исключение фазы call.

    Секции отчёта (в том числе «Contract violations») не используем: тест,
    упавший на СВОЕЙ проверке (например, утечка по BR-08), мог попутно собрать
    нарушение контракта известного дефекта — совпадение по секции спрятало бы
    новый дефект под старым номером. Тест, падающий только на контракте, падает
    через хук отложенной проверки, и его исключение — сам текст нарушения.

    Берём сообщение исключения, а не отформатированный трейсбек: вид трейсбека
    зависит от --tb (префиксы «E   », исходный код теста). Цветовые ANSI-коды
    вырезаем: иначе шаблон зависел бы от того, цветной ли терминал.
    """
    if call.excinfo is None:
        return ""
    return ANSI_ESCAPE.sub("", str(call.excinfo.value))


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
        self.by_test = {}  # node id → записи реестра (обычно одна)
        for defect in self.defects:
            for node_id in defect.tests:
                self.by_test.setdefault(node_id, []).append(defect)
        self.collected = set()
        self.version = None
        self.counts = {defect.issue: Counter() for defect in self.defects}
        self.attention = []  # (node id, пояснение) для сводки: unexpected и fixed

    def active_defects(self, node_id):
        """Записи теста, которые действуют на текущей сборке."""
        if self.version is None:
            return []
        return [d for d in self.by_test.get(node_id, ()) if self.version in d.builds]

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
        for node_id, defects in self.by_test.items():
            if node_id in self.collected:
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
        if any(item.nodeid in self.by_test for item in session.items):
            self.version = fetch_build_version(BASE_URL)

    # --- исход теста -------------------------------------------------------------------

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        report = outcome.get_result()
        if report.when != "call":
            return  # падения setup / teardown — не дефект продукта, оставляем как есть
        defects = self.active_defects(item.nodeid)
        if not defects:
            return

        if report.passed:
            messages = [
                f"#{d.issue} looks fixed on {self.version}: test passed — "
                f"close the issue and remove it from {REGISTRY_FILE.name}"
                for d in defects
            ]
            report.outcome = "failed"
            report.longrepr = failure_from_message(item, "\n".join(messages))
            self._count(defects, "fixed", item.nodeid, messages)
            return

        if not report.failed:
            return  # skipped — сопоставлять нечего

        text = failure_text(call)
        matched = [d for d in defects if d.matches(text)]
        if matched:
            report.outcome = "skipped"
            report.wasxfail = "; ".join(d.reason for d in matched)
            for defect in matched:
                self.counts[defect.issue]["xfailed"] += 1
            return

        messages = [
            f"expected known defect #{d.issue}, but the failure is different — investigate\n"
            f"{d.describe_match()}"
            for d in defects
        ]
        report.sections.append(("Known defects", "\n".join(messages)))
        self._count(defects, "unexpected", item.nodeid, messages)

    def _count(self, defects, kind, node_id, messages):
        for defect in defects:
            self.counts[defect.issue][kind] += 1
        self.attention.append((node_id, messages[0].splitlines()[0]))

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
            f"{'issue':<6} {'xfailed':>7} {'unexpected':>10} {'fixed':>5}  title"
        )
        for defect in active:
            counts = self.counts[defect.issue]
            terminalreporter.write_line(
                f"{'#' + str(defect.issue):<6} {counts['xfailed']:>7} "
                f"{counts['unexpected']:>10} {counts['fixed']:>5}  {defect.title}"
            )
        for node_id, message in self.attention:
            terminalreporter.write_line(f"  {node_id}: {message}", red=True)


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
