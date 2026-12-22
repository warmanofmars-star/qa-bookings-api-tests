import pytest
import requests
from pymongo import MongoClient

from api.auth_api import AuthApi
from api.bookings_api import BookingsApi, CreatedIds
from api.rooms_api import RoomsApi
from api.statistics_api import StatisticsApi
from config import ADMIN, BASE_URL, MONGO_URL, OTHER_USER, USER
from data.builders import booking_payload
from db.bookings_db import BookingsDb
from utils import contract

# Реестр известных дефектов (tests/known_defects.yaml): знакомые падения → xfailed.
pytest_plugins = ["tests.known_defects"]

# Заведомо невалидный Bearer-токен: похож на JWT, но подпись не сходится.
INVALID_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhdXRvdGVzdCJ9.invalid-signature"


# --- Отложенная проверка контракта («сначала поведение, потом контракт») ---------------
#
# Клиенты записывают нарушения контракта в utils.contract, а не падают сразу.
# Хуки ниже решают, что с ними делать: если проверки теста прошли — тест падает
# с перечнем нарушений; если тест упал сам — его ошибка остаётся главной, а нарушения
# идут в отчёт секцией «Contract violations». Так тест сначала говорит о нарушенном
# правиле, и один дефект контракта не маскирует другой дефект (локализация).


def _format_violations(violations):
    """Перечень нарушений; в первой строке — суть первого (видна в -rf)."""
    first_line = violations[0].splitlines()[0]
    lines = [f"{len(violations)} contract violation(s); first: {first_line}"]
    lines += [f"\n{number}. {text}" for number, text in enumerate(violations, 1)]
    return "\n".join(lines)


def _add_violations_section(item, when, violations):
    if violations:
        item.add_report_section(when, "Contract violations", _format_violations(violations))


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
    violations = contract.take_violations()
    if not violations:
        return
    if outcome.excinfo is None:
        # Все проверки теста прошли, но контракт нарушен: тест FAILED.
        failure = pytest.fail.Exception(_format_violations(violations), pytrace=False)
        outcome.force_exception(failure)
    else:
        # Тест упал на своей проверке: она главная, контракт — дополнительной секцией.
        _add_violations_section(item, "call", violations)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    yield
    # Сбор завершается при любом исходе; нарушения из teardown фикстур — секцией.
    _add_violations_section(item, "teardown", contract.stop_collecting())


def get_token(auth_api, credentials):
    response = auth_api.login(credentials)
    assert response.status_code == 200
    return response.json()["accessToken"]


@pytest.fixture
def base_url():
    return BASE_URL


@pytest.fixture
def auth_api(base_url):
    return AuthApi(base_url)


@pytest.fixture
def user_token(auth_api):
    return get_token(auth_api, USER)


@pytest.fixture
def other_user_token(auth_api):
    """Токен второго пользователя (mark): для проверок чужих броней, BR-08."""
    return get_token(auth_api, OTHER_USER)


@pytest.fixture
def admin_token(auth_api):
    return get_token(auth_api, ADMIN)


# Клиенты user / mark / admin сами регистрируют созданные брони
# в bookings_to_delete — уборка после теста без ручного append.
@pytest.fixture
def user_bookings_api(base_url, user_token, bookings_to_delete):
    return BookingsApi(base_url, user_token, created_ids=bookings_to_delete)


@pytest.fixture
def other_user_bookings_api(base_url, other_user_token, bookings_to_delete):
    """Клиент бронирований от имени второго пользователя (mark)."""
    return BookingsApi(base_url, other_user_token, created_ids=bookings_to_delete)


@pytest.fixture
def admin_bookings_api(base_url, admin_token, bookings_to_delete):
    return BookingsApi(base_url, admin_token, created_ids=bookings_to_delete)


# Анонимный клиент и клиент с невалидным токеном тоже пишут в реестр:
# если из-за дефекта сервер всё же создаст бронь (201), уборка её удалит.
@pytest.fixture
def anonymous_bookings_api(base_url, bookings_to_delete):
    """Клиент без токена: заголовок Authorization не отправляется."""
    return BookingsApi(base_url, created_ids=bookings_to_delete)


@pytest.fixture
def invalid_token():
    """Заведомо невалидный токен: ожидаемый ответ защищённых эндпоинтов — 401 (§8 Auth)."""
    return INVALID_TOKEN


@pytest.fixture
def invalid_token_bookings_api(base_url, invalid_token, bookings_to_delete):
    """Клиент бронирований с невалидным Bearer-токеном."""
    return BookingsApi(base_url, invalid_token, created_ids=bookings_to_delete)


@pytest.fixture
def user_statistics_api(base_url, user_token):
    """Статистика от имени anna (scope own)."""
    return StatisticsApi(base_url, user_token)


@pytest.fixture
def other_user_statistics_api(base_url, other_user_token):
    """Статистика от имени mark (scope own)."""
    return StatisticsApi(base_url, other_user_token)


@pytest.fixture
def admin_statistics_api(base_url, admin_token):
    """Статистика от имени admin (scope all)."""
    return StatisticsApi(base_url, admin_token)


@pytest.fixture
def anonymous_statistics_api(base_url):
    """Статистика без токена."""
    return StatisticsApi(base_url)


@pytest.fixture
def invalid_token_statistics_api(base_url, invalid_token):
    """Статистика с невалидным Bearer-токеном."""
    return StatisticsApi(base_url, invalid_token)


@pytest.fixture
def rooms_api(base_url):
    """Клиент публичных эндпоинтов номеров (без токена)."""
    return RoomsApi(base_url)


@pytest.fixture
def cleanup_bookings_api(base_url, admin_token):
    """Клиент admin для уборки: без проверки контракта.

    Teardown проверяет только 204 — возможный дефект контракта DELETE
    не должен превращать весь набор в ошибки teardown. Реестра нет:
    уборка сама ничего не создаёт.
    """
    return BookingsApi(base_url, admin_token, check_contract=False)


@pytest.fixture
def readback_api(base_url, admin_token):
    """Клиент admin для проверочных чтений: видит все брони, без проверки контракта и реестра.

    Контракт проверяется у операции под тестом; read-back GET лишь подтверждает
    бизнес-правило. Контракт GET /api/bookings/{id} охраняют отдельные тесты,
    поэтому один дефект GET не должен ронять тесты других правил.
    """
    return BookingsApi(base_url, admin_token, check_contract=False)


@pytest.fixture
def bookings_to_delete(cleanup_bookings_api):
    """Реестр созданных броней; после теста все они удаляются от имени admin."""
    ids = CreatedIds()
    yield ids
    not_deleted = []
    for booking_id in ids:
        response = cleanup_bookings_api.delete(booking_id)
        if response.status_code != 204:
            not_deleted.append(f"{booking_id}: {response.status_code} {response.text}")
    assert not not_deleted, f"Cleanup failed: {not_deleted}"


@pytest.fixture
def new_booking(user_bookings_api):
    """Бронь anna; уборку обеспечивает реестр клиента."""
    response = user_bookings_api.create(booking_payload())
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def booking_in_status(user_bookings_api, admin_bookings_api):
    """Фабрика: новая бронь anna в нужном статусе, только разрешёнными переходами (BR-06).

    pending   — просто создать;
    confirmed — admin: pending → confirmed;
    cancelled — владелец (anna): pending → cancelled.
    Подтверждение от имени user не используем: открытый вопрос Q2 в COVERAGE.md.
    payload — тело брони (например, в окне BR-04); по умолчанию — свободный слот.
    Возвращает бронь из последнего ответа; уборку обеспечивает реестр клиентов.
    """
    who_sets = {"confirmed": admin_bookings_api, "cancelled": user_bookings_api}

    def make(status, payload=None):
        assert status in ("pending", *who_sets), f"Unknown status {status!r}"
        response = user_bookings_api.create(payload or booking_payload())
        assert response.status_code == 201, response.text
        booking = response.json()
        if status == "pending":
            return booking

        response = who_sets[status].change_status(booking["id"], status)
        assert response.status_code == 200, (
            f"Cannot prepare a {status} booking: {response.status_code} {response.text}"
        )
        booking = response.json()
        assert booking["status"] == status, response.text
        return booking

    return make


@pytest.fixture
def db_name(base_url):
    """Имя базы той сборки, которую тестируем: из GET /api/info."""
    url = f"{base_url}/api/info"
    try:
        response = requests.get(url, timeout=10)
    except requests.RequestException as error:
        raise RuntimeError(
            f"Cannot get database name: {url} is unavailable ({type(error).__name__})"
        ) from None
    assert response.status_code == 200, (
        f"Cannot get database name: {url} -> {response.status_code} {response.text}"
    )
    database = response.json().get("database")
    assert database, f"Cannot get database name: no 'database' in {url}"
    return database


@pytest.fixture(scope="session")
def mongo_client():
    """Одно подключение к MongoDB на весь запуск тестов."""
    client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    yield client
    client.close()


@pytest.fixture
def bookings_db(mongo_client, db_name):
    """Коллекция bookings в базе тестируемой сборки."""
    return BookingsDb(mongo_client[db_name])
