"""Плагин pytest: один ранний health-check стенда (GET /ready) за сессию.

Стенд недоступен — запуск останавливается одним понятным сообщением,
а не сотней одинаковых трейсбеков в каждом тесте.
Не срабатывает при --collect-only и когда тестов к запуску нет; selftests
этот плагин не подключают (он подключается из tests/conftest.py).
"""

import pytest
import requests

from config import BASE_URL

READY_TIMEOUT = 5  # секунд: живой стенд отвечает мгновенно


def stand_problem(base_url):
    """None, если стенд готов; иначе — описание проблемы."""
    url = f"{base_url}/ready"
    try:
        response = requests.get(url, timeout=READY_TIMEOUT)
    except requests.RequestException as error:
        return f"{url} is unavailable ({type(error).__name__})"
    if response.status_code != 200:
        return f"{url} -> {response.status_code} {response.text[:200]}"
    return None


# wrapper: выполняется раньше всех обычных реализаций хука, в том числе
# запроса версии сборки в реестре известных дефектов (tests/known_defects.py).
@pytest.hookimpl(wrapper=True)
def pytest_runtestloop(session):
    if not session.config.option.collectonly and session.items:
        problem = stand_problem(BASE_URL)
        if problem:
            pytest.exit(
                # 3.1.0-rc в compose стенда — в профиле candidate: простой up её не поднимает.
                f"stand is not ready: {problem}. Start the stand in qa-bookings-advanced "
                f"(3.0.0: docker compose up -d; "
                f"3.1.0-rc: docker compose --profile candidate up -d) or check BASE_URL",
                returncode=pytest.ExitCode.USAGE_ERROR,
            )
    return (yield)
