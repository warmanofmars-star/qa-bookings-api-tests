"""Плагин pytest: отчёт Allure поверх allure-pytest. Работает только с --alluredir.

Без ключа плагин лишь проверяет номера правил в маркерах br(...). С ключом:
- запросы клиентов api/ становятся шагами (api/http_client.py, utils/allure_http.py);
- разметка: сборка → файл → тест, feature — правило из br(...), story — тема файла;
- historyId зависит от теста и сборки: две сборки в одной папке — разные результаты;
- решения реестра известных дефектов и нарушения контракта видны в результате;
- всё, что пишется на диск, проходит маскировку секретов (utils/masking.py).

Порядок хуков. Результат теста заполняет allure_listener (allure-pytest), а мы его
дополняем, поэтому наши обёртки — tryfirst, то есть внешние: код после yield
выполняется последним. Реестр дефектов меняет отчёт pytest раньше всех (trylast).
"""

import json
import platform
import re
from pathlib import Path
from urllib.parse import urlsplit

import allure_pytest.plugin
import attr
import pytest
import requests
from allure_commons import hookimpl as allure_hookimpl
from allure_commons.logger import AllureFileLogger
from allure_commons.model2 import (
    Label,
    Link,
    Parameter,
    Status,
    StatusDetails,
    TestStepResult,
)
from allure_commons.types import AttachmentType, LabelType, LinkType
from allure_commons.utils import md5, now, represent, uuid4

from api import http_client
from config import BASE_URL
from data.requirements import rule_title
from tests.contract_check import VIOLATIONS
from tests.known_defects import VERDICT, contract_failure, unique
from utils.allure_http import HttpRecorder
from utils.contract import format_violations
from utils.masking import MASK, is_secret_name, mask

NO_RULE = "No requirement marker"
SUITE_LABELS = {LabelType.PARENT_SUITE, LabelType.SUITE, LabelType.SUB_SUITE}
MEMORY_ADDRESS = re.compile(r"\bat 0x[0-9a-fA-F]+")

# --- Категории дефектов (categories.json) -------------------------------------------------
# Allure сверяет messageRegex с сообщением целиком. Категории 2–4 не пересекаются.

_CONTRACT = (
    r"(?:Failed: \d+ contract violation|\S*ContractViolation: "
    r"|new contract violation next to known defect)"
)
_STAND = (
    r"(?:(?:Setup|Teardown) failed: |requests\.exceptions\.|pymongo\.errors\."
    r"|RuntimeError: Cannot get )"
)
CATEGORIES = [
    {
        "name": "Known defects",
        "matchedStatuses": [Status.SKIPPED],
        "messageRegex": r"(?s)XFAIL known defect #.*",
    },
    {
        "name": "Contract violations",
        "matchedStatuses": [Status.FAILED],
        "messageRegex": rf"(?s){_CONTRACT}.*",
    },
    {
        "name": "Stand and preparation failures",
        "matchedStatuses": [Status.FAILED, Status.BROKEN],
        "messageRegex": rf"(?s){_STAND}.*",
    },
    {
        "name": "Test failures",
        "matchedStatuses": [Status.FAILED, Status.BROKEN],
        "messageRegex": rf"(?s)(?!{_CONTRACT}|{_STAND}).*",
    },
]


# --- Запись файлов с маскировкой ------------------------------------------------------------


def mask_item(value):
    """Маскирует все строки объекта модели Allure (шаги, параметры, ошибки — вглубь)."""
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        value[:] = [mask_item(item) for item in value]
    elif attr.has(type(value)):
        if isinstance(value, Parameter) and value.value and is_secret_name(value.name):
            value.value = MASK
        for field in attr.fields(type(value)):
            setattr(value, field.name, mask_item(getattr(value, field.name)))
    return value


def mask_body(body):
    """Тело вложения; байты, которые не текст (картинка), остаются как есть."""
    if isinstance(body, str):
        return mask(body)
    try:
        return mask(bytes(body).decode("utf-8")).encode("utf-8")
    except UnicodeDecodeError:
        return body


class MaskingFileLogger(AllureFileLogger):
    """Единственный путь на диск: ни результат, ни вложение не пишутся без маскировки."""

    @allure_hookimpl
    def report_result(self, result):
        super().report_result(mask_item(result))

    @allure_hookimpl
    def report_container(self, container):
        # Служебные финализаторы pytest («fixture::<lambda>») без статуса и шагов — шум.
        container.afters = [after for after in container.afters if after.status or after.steps]
        super().report_container(mask_item(container))

    @allure_hookimpl
    def report_globals(self, globals_item):
        super().report_globals(mask_item(globals_item))

    @allure_hookimpl
    def report_attached_data(self, body, file_name):
        super().report_attached_data(mask_body(body), file_name)

    @allure_hookimpl
    def report_attached_file(self, source, file_name):
        super().report_attached_data(mask_body(Path(source).read_bytes()), file_name)


# --- Разметка -------------------------------------------------------------------------------


def rules_of(item):
    """Правила теста из маркеров br(...), без повторов, по алфавиту."""
    return sorted({rule for mark in item.iter_markers("br") for rule in mark.args})


def story_of(path):
    """Тема файла: test_booking_price.py → «Booking price»."""
    words = Path(path).stem.removeprefix("test_").split("_")
    words = [{"api": "API", "db": "DB"}.get(word, word) for word in words]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def history_id(node_id, version):
    """Один тест на одной сборке — один id; node id уже содержит id параметров."""
    return md5(f"{node_id}\n{version}")


def stable_parameters(item):
    """Параметры теста для отчёта: функции и объекты — id параметра, а не адрес в памяти."""
    callspec = getattr(item, "callspec", None)
    if callspec is None:
        return []
    # id каждого parametrize по отдельности; не сошлось — id теста целиком.
    ids = {}
    marks = list(item.iter_markers("parametrize"))
    parts = list(getattr(callspec, "_idlist", ()))
    if len(marks) == len(parts):
        for mark, part in zip(marks, parts, strict=True):
            names = mark.args[0] if mark.args else mark.kwargs.get("argnames", ())
            names = names.split(",") if isinstance(names, str) else names
            ids.update({name.strip(): part for name in names})
    result = []
    for name, value in callspec.params.items():
        shown = represent(value)
        if callable(value) or MEMORY_ADDRESS.search(shown):
            shown = str(ids.get(name, callspec.id))
        result.append(Parameter(name=name, value=shown))
    return result


# --- Плагин ---------------------------------------------------------------------------------


def fetch_build_info(base_url):
    """version и build из GET /api/info; без них результаты двух сборок не различить."""
    url = f"{base_url}/api/info"
    try:
        response = requests.get(url, timeout=10)
        body = response.json() if response.status_code == 200 else {}
        return body["version"], body["build"]
    except (requests.RequestException, KeyError, TypeError) as error:
        pytest.exit(
            f"allure report: cannot get build info from {url} ({type(error).__name__}); "
            f"start the stand or run without --alluredir",
            returncode=pytest.ExitCode.USAGE_ERROR,
        )


def public_url(url):
    """Адрес без логина и пароля."""
    parts = urlsplit(url)
    return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl()


def write_environment(path, version, build, base_url):
    """Дописывает сборку в environment.properties: прогоны двух сборок лежат в одной папке."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    values = dict(line.split("=", 1) for line in lines if "=" in line)
    values[f"{version}.build"] = build
    values[f"{version}.url"] = public_url(base_url)
    values[f"{version}.python"] = platform.python_version()
    text = "".join(f"{key}={value}\n" for key, value in sorted(values.items()))
    path.write_text(mask(text), encoding="utf-8", newline="\n")


class AllureReportPlugin:
    """Состояние на сессию: папка результатов и сборка."""

    def __init__(self, config):
        self.config = config
        self.directory = Path(config.option.allure_report_dir).absolute()
        self.version = self.build = None

    @property
    def reporter(self):
        """AllureReporter из allure-pytest: в нём открытый результат теста."""
        return self.config.pluginmanager.get_plugin("allure_listener").allure_logger

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtestloop(self, session):
        # Проверка стенда (stand_check) — обёртка этого хука, она уже прошла.
        if session.config.option.collectonly or not session.items:
            return
        self.version, self.build = fetch_build_info(BASE_URL)
        write_environment(
            self.directory / "environment.properties", self.version, self.build, BASE_URL
        )
        (self.directory / "categories.json").write_text(
            json.dumps(CATEGORIES, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        http_client.set_recorder(HttpRecorder(self.reporter))

    def pytest_unconfigure(self):
        http_client.set_recorder(None)

    # --- вся разметка — здесь ---

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_teardown(self, item):
        yield
        result = self.reporter.get_test(None)
        if result is None:
            return
        result.historyId = history_id(item.nodeid, self.version)
        result.parameters = [Parameter(name="build", value=self.version), *stable_parameters(item)]
        labels = [label for label in result.labels if label.name not in SUITE_LABELS]
        labels.append(Label(LabelType.PARENT_SUITE, f"{self.version} ({self.build})"))
        labels.append(Label(LabelType.SUITE, item.path.name))
        features = [rule_title(rule) for rule in rules_of(item)] or [NO_RULE]
        labels += [Label(LabelType.FEATURE, feature) for feature in features]
        labels.append(Label(LabelType.STORY, story_of(item.path)))
        result.labels = labels

    # --- исход теста ---

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        report = (yield).get_result()
        result = self.reporter.get_test(None)
        if result is None:
            return
        if report.when == "call":
            self._attach_violations(item, call, result)
            self._apply_verdict(item, result)
            return
        # Нарушения контракта в подготовке и уборке: секция из tests/contract_check.py.
        for name, content in report.sections:
            if name == f"Captured Contract violations {report.when}":
                self._attach(result, f"Contract violations ({report.when})", content)
        if report.failed:
            self._mark_preparation_failure(report, call, result)

    def _attach(self, result, name, text):
        self.reporter.attach_data(
            uuid4(),
            text,
            name=name,
            attachment_type=AttachmentType.TEXT,
            parent_uuid=result.uuid,
        )

    def _attach_violations(self, item, call, result):
        """Все нарушения теста одним вложением — при любом исходе, в том числе xfailed."""
        violations = list(item.stash.get(VIOLATIONS, []))
        if call.excinfo is not None:
            violations += contract_failure(item, call)
        if violations:
            self._attach(result, "Contract violations", format_violations(unique(violations)))

    @staticmethod
    def _apply_verdict(item, result):
        """Решение реестра: ссылки на issue и текст.

        xfailed — статус уже стоит; not reproduced — passed и шаг с текстом реестра;
        остальное — failed с текстом реестра.
        """
        verdict = item.stash.get(VERDICT, None)
        if verdict is None:
            return
        for defect in verdict.defects:
            name = f"#{defect.issue} {defect.title}"
            result.links.append(Link(LinkType.ISSUE, defect.url, name))
        if verdict.kind == "xfailed":
            return  # статус skipped и причину уже поставил allure-pytest
        if verdict.kind == "not reproduced":
            time = now()
            name = verdict.text[:1].upper() + verdict.text[1:]
            result.steps.append(
                TestStepResult(name=name, status=Status.PASSED, start=time, stop=time)
            )
            return
        details = result.statusDetails or StatusDetails()
        original = f"\n\n{details.message}" if details.message else ""
        result.status = Status.FAILED
        result.statusDetails = StatusDetails(
            message=f"{verdict.text}{original}", trace=details.trace
        )

    def _mark_preparation_failure(self, report, call, result):
        """Сбой фикстуры — broken: это не проверка теста, даже если упал assert."""
        message = call.excinfo.exconly()
        text = f"{report.when.capitalize()} failed: {message}"
        own = result.statusDetails is not None and result.statusDetails.message == message
        if own or result.status == Status.SKIPPED:
            result.status = Status.BROKEN
            result.statusDetails = StatusDetails(message=text, trace=report.longreprtext)
        else:  # тест уже упал сам: его ошибка главная, сбой уборки — вложением
            self._attach(result, f"{report.when.capitalize()} error", text)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    """Опечатка в номере правила — ошибка сразу, с Allure и без него."""
    for item in items:
        for rule in rules_of(item):
            try:
                rule_title(rule)
            except ValueError as error:
                raise pytest.UsageError(f"{item.nodeid}: br marker: {error}") from None


# tryfirst: allure-pytest создаёт запись файлов в своём pytest_configure; к этому
# моменту на её месте уже должна стоять маскирующая.
@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    if not getattr(config.option, "allure_report_dir", None):
        return
    if config.pluginmanager.has_plugin("allure_listener"):
        raise pytest.UsageError("allure report: masking must be set up before allure-pytest")
    original = allure_pytest.plugin.AllureFileLogger
    allure_pytest.plugin.AllureFileLogger = MaskingFileLogger
    config.add_cleanup(lambda: setattr(allure_pytest.plugin, "AllureFileLogger", original))
    config.pluginmanager.register(AllureReportPlugin(config), "allure-report")
