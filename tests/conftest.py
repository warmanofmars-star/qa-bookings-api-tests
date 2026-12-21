import pytest
import requests
from pymongo import MongoClient

from api.auth_api import AuthApi
from api.bookings_api import BookingsApi, CreatedIds
from api.rooms_api import RoomsApi
from config import ADMIN, BASE_URL, MONGO_URL, OTHER_USER, USER
from data.builders import booking_payload
from db.bookings_db import BookingsDb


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


@pytest.fixture
def anonymous_bookings_api(base_url):
    """Клиент без токена: заголовок Authorization не отправляется."""
    return BookingsApi(base_url)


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
