"""Служебные адреса — REQUIREMENTS.md §9: /health, /ready, /api/info.

Smoke: быстрые проверки, что стенд жив и это та сборка (pytest -m smoke).
Контракт ответов проверяет ServiceApi. Все три адреса публичные (§2, матрица доступа).
"""

import re
from datetime import UTC, datetime

import pytest

from api.service_api import ServiceApi
from utils.contract import describe_response

pytestmark = [pytest.mark.smoke, pytest.mark.br("§9")]

VERSION = re.compile(r"^\d+\.\d+\.\d+(-rc(\.\d+)?)?$")  # 3.0.0, 3.1.0-rc


@pytest.fixture
def service_api(base_url):
    """Клиент без токена."""
    return ServiceApi(base_url)


def ok_json(response):
    """Тело ответа 200."""
    assert response.status_code == 200, describe_response(response)
    return response.json()


def expected_build(version):
    """Сборка по версии: 3.1.0-rc — release-candidate, 3.0.0 — stable."""
    return "release-candidate" if "-rc" in version else "stable"


def test_health(service_api):
    response = service_api.health()
    assert ok_json(response)["status"] == "ok", describe_response(response)


def test_ready(service_api):
    response = service_api.ready()
    body = ok_json(response)
    assert (body["ready"], body["database"]) == (True, "up"), describe_response(response)


def test_info(service_api):
    response = service_api.info()
    info = ok_json(response)
    where = describe_response(response)

    assert info["name"] == "QA Bookings", where
    assert VERSION.match(info["version"]), f"Unexpected version format.\n{where}"
    assert info["build"] == expected_build(info["version"]), (
        f"Version {info['version']} must be build {expected_build(info['version'])!r}.\n{where}"
    )
    assert info["database"].startswith("qa_bookings_"), where
    # today — дата сервера в UTC (BR-02): та же, что у serverTime того же ответа.
    server_time = datetime.fromisoformat(info["serverTime"])
    assert server_time.tzinfo is not None, f"serverTime has no time zone.\n{where}"
    utc_date = server_time.astimezone(UTC).date().isoformat()
    assert info["today"] == utc_date, f"today must be the UTC date of serverTime.\n{where}"


SERVICE_OPERATIONS = {
    "health": ServiceApi.health,
    "ready": ServiceApi.ready,
    "info": ServiceApi.info,
}


@pytest.mark.br("§2")
@pytest.mark.parametrize("operation", SERVICE_OPERATIONS)
@pytest.mark.parametrize("viewer", ["anna", "mark", "admin"])
def test_service_with_token_answers_as_anonymous(
    base_url, service_api, token_of, viewer, operation
):
    """С токеном ответ тот же, что без токена (serverTime у /api/info — свой у каждого)."""
    call = SERVICE_OPERATIONS[operation]

    anonymous = ok_json(call(service_api))
    response = call(ServiceApi(base_url, token_of(viewer)))
    with_token = ok_json(response)

    anonymous.pop("serverTime", None)
    with_token.pop("serverTime", None)
    assert with_token == anonymous, describe_response(response)
