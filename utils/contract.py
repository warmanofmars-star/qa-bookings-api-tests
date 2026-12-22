"""Проверка ответа API по контракту contracts/openapi.yaml."""

from dataclasses import dataclass
from pathlib import Path

import jsonschema
import yaml

SPEC_FILE = Path(__file__).resolve().parent.parent / "contracts" / "openapi.yaml"
SPEC = yaml.safe_load(SPEC_FILE.read_text(encoding="utf-8"))


def _resolve(item):
    """Заменяет {"$ref": "#/components/..."} на сам объект."""
    while "$ref" in item:
        target = SPEC
        for part in item["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        item = target
    return item


def describe_response(response):
    """Метод, полный URL, статус и тело ответа: всё, что нужно для разбора падения."""
    request = response.request
    return f"{request.method} {request.url} -> {response.status_code}\nBody: {response.text}"


def _documented_responses(path, method):
    """Описанные в спецификации ответы операции; опечатка в path/method — ошибка теста."""
    try:
        return SPEC["paths"][path][method.lower()]["responses"]
    except KeyError:
        raise KeyError(f"Operation {method.upper()} {path} is not in openapi.yaml") from None


# --- Ошибки схемы: все, в детерминированном порядке --------------------------------------


@dataclass(frozen=True)
class SchemaError:
    """Ошибка схемы JSON; одинаковые ошибки элементов массива — одна запись."""

    location: str  # путь в теле: "totalPrice", "items/*" (элемент любого индекса), "<root>"
    message: str
    count: int = 1  # сколько элементов массива дают эту ошибку; 1 — без группировки

    def __str__(self):
        suffix = ""
        if "*" in self.location.split("/"):
            suffix = f" ({self.count} item{'' if self.count == 1 else 's'})"
        return f"at {self.location}: {self.message}{suffix}"


def schema_errors(instance, schema):
    """Все ошибки схемы (iter_errors), а не первая, как у jsonschema.validate.

    Индексы массивов заменяются на «*»: одна и та же ошибка в items/0, items/1, …
    становится одной записью items/* с числом элементов. Ошибки с разным текстом
    не объединяются, даже в одном элементе. Порядок — по пути и тексту, не по
    порядку обхода схемы: так отчёт и шаблоны реестра от него не зависят.
    """
    validator_class = jsonschema.validators.validator_for(schema)
    validator = validator_class(schema, format_checker=jsonschema.FormatChecker())
    counts = {}
    for error in validator.iter_errors(instance):
        parts = tuple("*" if isinstance(part, int) else str(part) for part in error.absolute_path)
        key = (parts, error.message)
        counts[key] = counts.get(key, 0) + 1
    return [
        SchemaError("/".join(parts) or "<root>", message, count)
        for (parts, message), count in sorted(counts.items())
    ]


# --- Нарушения контракта -----------------------------------------------------------------


@dataclass(frozen=True)
class Violation:
    """Одно нарушение контракта в одном ответе."""

    operation: str  # операция как в спецификации: "GET /api/bookings/{id}"
    problem: str  # суть: "body does not match schema at totalPrice: …"
    response: str  # describe_response(): метод, URL, статус и тело ответа

    @property
    def summary(self):
        """Одна строка о сути нарушения, без тела ответа."""
        return f"Contract {self.operation}: {self.problem}"

    @property
    def request_line(self):
        """Метод, URL и статус: «GET http://… -> 200»."""
        return self.response.splitlines()[0]

    def __str__(self):
        # Этот текст сверяет с шаблонами contract реестр известных дефектов:
        # суть и запрос, но не тело — шаблон не должен зависеть от тестовых данных.
        return f"{self.summary}\n{self.request_line}"


def format_violations(violations):
    """Нумерованный перечень; запрос и тело — один раз на группу подряд идущих
    нарушений одного ответа. В первой строке — суть первого нарушения (видна в -rf)."""
    lines = [f"{len(violations)} contract violation(s); first: {violations[0].summary}"]
    for number, violation in enumerate(violations, 1):
        if number == 1 or violation.response != violations[number - 2].response:
            lines.append("")
        lines.append(f"{number}. {violation.summary}")
        last_of_response = (
            number == len(violations) or violations[number].response != violation.response
        )
        if last_of_response:
            lines += [f"   {line}" for line in violation.response.splitlines()]
    return "\n".join(lines)


class ContractViolation(AssertionError):
    """Ответ нарушает контракт; violations — все найденные нарушения (список Violation)."""

    def __init__(self, violations):
        self.violations = list(violations)
        super().__init__(self._message())

    def _message(self):
        first = self.violations[0]
        if len(self.violations) == 1:
            lines = [first.summary]
        else:
            lines = [f"Contract {first.operation}: {len(self.violations)} violations"]
            lines += [f"  {n}. {v.problem}" for n, v in enumerate(self.violations, 1)]
        return "\n".join([*lines, first.response])


def contract_violations(response, path, method):
    """Все нарушения контракта операции в ответе; пустой список — ответ корректен.

    path — шаблон пути КАК В СПЕЦИФИКАЦИИ, например "/api/bookings/{id}".

    1. Статус-код описан для этой операции.
    2. Если тело не описано (например, 204) — тело пустое.
    3. Content-Type — один из описанных.
    4. JSON-тело соответствует схеме из контракта: все ошибки схемы, а не первая.

    Шаги 1–3 при провале останавливают проверку: дальше сверять не с чем.
    """
    responses = _documented_responses(path, method)
    operation = f"{method.upper()} {path}"
    where = describe_response(response)

    def violation(problem):
        return [Violation(operation, problem, where)]

    # 1. Такой код ответа вообще описан в контракте?
    status = str(response.status_code)
    if status not in responses:
        return violation(f"status {status} is not documented. Documented: {list(responses)}")
    content = _resolve(responses[status]).get("content")

    # 2. Тело не описано (например, 204) — значит, его не должно быть.
    if not content:
        return [] if response.content == b"" else violation(f"body must be empty for {status}")

    # 3. Формат ответа (Content-Type) такой, как описан?
    content_type = response.headers.get("Content-Type", "").split(";")[0]
    if content_type not in content:
        return violation(
            f"Content-Type {content_type!r} is not documented. Documented: {list(content)}"
        )
    if content_type != "application/json":
        return []

    # 4. JSON-тело соответствует схеме из контракта?
    try:
        body = response.json()
    except ValueError:
        return violation("body is not valid JSON")

    # "components" нужен, чтобы внутри схемы работали ссылки "$ref".
    schema = {**content["application/json"]["schema"], "components": SPEC["components"]}
    return [
        Violation(operation, f"body does not match schema {error}", where)
        for error in schema_errors(body, schema)
    ]


def assert_matches_openapi(response, path, method):
    """Проверяет ответ по контракту операции (шаги — в contract_violations).

    Падает сразу, но с перечнем ВСЕХ нарушений: ContractViolation (наследник
    AssertionError) с полем violations, в сообщении — метод, URL, статус и тело.
    """
    __tracebackhide__ = True  # в трейсбеке pytest — строка теста, а не этой функции
    violations = contract_violations(response, path, method)
    if violations:
        raise ContractViolation(violations)


# --- Отложенная проверка контракта в API-клиентах -------------------------------------
#
# Принцип «сначала поведение, потом контракт»: клиент не прерывает тест на первом
# нарушении схемы, а записывает его. Тогда тест сначала сообщает о нарушенном
# бизнес-правиле (например, 200 вместо 404 по BR-08), а нарушения контракта плагин
# tests/contract_check.py показывает после — отдельной секцией или как причину
# падения, если все проверки теста прошли. Так один дефект контракта не маскирует
# другой дефект.

_violations = None  # список Violation текущего теста; None — сбор не идёт


def start_collecting():
    """Начинает сбор нарушений для нового теста (старые отбрасываются)."""
    global _violations
    _violations = []


def stop_collecting():
    """Завершает сбор и возвращает накопленные нарушения."""
    global _violations
    collected, _violations = _violations or [], None
    return collected


def take_violations():
    """Забирает накопленные нарушения; сбор продолжается с пустого списка."""
    global _violations
    if _violations is None:
        return []
    collected, _violations = _violations, []
    return collected


def check_response(response, path, method):
    """Проверка ответа клиентом: в тесте — отложенная, вне pytest — сразу.

    Внутри теста нарушения записываются и не прерывают тест. Без активного
    сбора (например, в отладочном скрипте) работает как assert_matches_openapi.
    """
    if _violations is None:
        assert_matches_openapi(response, path, method)
        return
    _violations.extend(contract_violations(response, path, method))
