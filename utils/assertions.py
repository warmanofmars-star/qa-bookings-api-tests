"""Общие проверки ответов API."""

from utils.contract import SPEC, _resolve, describe_response, schema_errors

# Схема единого формата ошибки (BR-11) прямо из контракта.
# "components" нужен, чтобы внутри схемы работали ссылки "$ref".
ERROR_SCHEMA = {
    **_resolve({"$ref": "#/components/schemas/ErrorResponse"}),
    "components": SPEC["components"],
}


def assert_error(response, status, code, fields=None):
    """Проверяет ответ-ошибку по контракту.

    1. Статус-код равен status.
    2. Тело соответствует схеме ErrorResponse из openapi.yaml (BR-11);
       при провале перечислены все ошибки схемы, а не первая.
    3. error.code равен code.
    4. Если передан fields: каждое поле есть в error.details[].field.

    При любом провале в сообщении есть метод, URL, статус и тело ответа.
    """
    where = describe_response(response)

    assert response.status_code == status, f"Expected status {status}.\n{where}"

    try:
        body = response.json()
    except ValueError:
        raise AssertionError(f"Body is not valid JSON.\n{where}") from None

    errors = schema_errors(body, ERROR_SCHEMA)
    if errors:
        listed = "\n".join(f"  - {error}" for error in errors)
        raise AssertionError(
            f"Body does not match ErrorResponse ({len(errors)} error(s)):\n{listed}\n{where}"
        )

    error = body["error"]
    assert error["code"] == code, f"Expected error.code {code!r}, got {error['code']!r}.\n{where}"

    if fields:
        actual = [detail["field"] for detail in error["details"]]
        missing = [field for field in fields if field not in actual]
        assert not missing, f"Fields {missing} are not in error.details (got {actual}).\n{where}"
