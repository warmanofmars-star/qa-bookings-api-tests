from dataclasses import dataclass
from datetime import date

import pytest
import requests
from pymongo import MongoClient

from api.auth_api import AuthApi, CreatedUsers
from api.bookings_api import BookingsApi, CreatedIds
from api.rooms_api import RoomsApi
from api.statistics_api import StatisticsApi
from config import ADMIN, BASE_URL, MONGO_URL, OTHER_USER, USER
from data.builders import booking_payload, user_payload
from db.bookings_db import BookingsDb
from db.users_db import UnsafeDelete, UsersDb
from utils.concurrency import required_rounds

# Отложенная проверка контракта (tests/contract_check.py) и реестр известных
# дефектов (tests/known_defects.yaml): знакомые падения → xfailed.
# Ранняя проверка стенда (tests/stand_check.py): недоступен — одна понятная ошибка.
# Отчёт Allure (tests/allure_report.py): работает только с --alluredir.
pytest_plugins = [
    "tests.contract_check",
    "tests.known_defects",
    "tests.stand_check",
    "tests.allure_report",
]


def pytest_configure():
    """Неверное CONCURRENCY_ROUNDS — одна ошибка до запуска, а не падение каждого теста."""
    try:
        required_rounds()
    except ValueError as error:
        raise pytest.UsageError(str(error)) from None


def pytest_report_header():
    return f"concurrent requests: {required_rounds()} counted rounds per test"


# Заведомо невалидный Bearer-токен: похож на JWT, но подпись не сходится.
INVALID_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhdXRvdGVzdCJ9.invalid-signature"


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


@pytest.fixture
def token_of(request):
    """Токен по имени: anna (user), mark (второй user), admin; вход — только для нужного."""
    fixtures = {"anna": "user_token", "mark": "other_user_token", "admin": "admin_token"}
    return lambda viewer: request.getfixturevalue(fixtures[viewer])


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


def server_info(base_url, what):
    """Тело GET /api/info; what — что из него нужно, для понятной ошибки."""
    url = f"{base_url}/api/info"
    try:
        response = requests.get(url, timeout=10)
    except requests.RequestException as error:
        raise RuntimeError(
            f"Cannot get {what}: {url} is unavailable ({type(error).__name__})"
        ) from None
    assert response.status_code == 200, (
        f"Cannot get {what}: {url} -> {response.status_code} {response.text}"
    )
    return response.json()


@pytest.fixture
def db_name(base_url):
    """Имя базы той сборки, которую тестируем: из GET /api/info."""
    database = server_info(base_url, "database name").get("database")
    assert database, f"Cannot get database name: no 'database' in {base_url}/api/info"
    return database


@pytest.fixture
def server_today(base_url):
    """Дата сервера (UTC) из GET /api/info.

    BR-02 сравнивает checkIn с ней, а не с локальными часами.
    """
    today = server_info(base_url, "server date").get("today")
    assert today, f"Cannot get server date: no 'today' in {base_url}/api/info"
    return date.fromisoformat(today)


@pytest.fixture
def free_room(base_url):
    """Фабрика: номер категории, свободный на [checkIn, checkOut), по GET /api/rooms/availability.

    Для дат вне сетки слотов (data/builders.py): сегодня, 29 февраля. На рабочем
    стенде там могут быть учебные брони. Контракт не проверяем — это подготовка.
    """
    api = RoomsApi(base_url, check_contract=False)

    def find(check_in, check_out, category="standard"):
        response = api.availability(checkIn=check_in, checkOut=check_out, category=category)
        assert response.status_code == 200, (
            f"Cannot find a free room for [{check_in}, {check_out}): {response.text}"
        )
        rooms = [item["number"] for item in response.json()["items"]]
        assert rooms, f"No free {category} room for [{check_in}, {check_out})"
        return rooms[0]

    return find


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


@pytest.fixture
def users_db(mongo_client, db_name):
    """Коллекция users в базе тестируемой сборки."""
    return UsersDb(mongo_client[db_name])


def _own_bookings(base_url, user):
    """id всех броней пользователя по GET /api/bookings от его имени (все страницы)."""
    response = AuthApi(base_url, check_contract=False).login(
        {"email": user.email, "password": user.password}
    )
    if response.status_code != 200:
        raise AssertionError(f"login {response.status_code} {response.text}")
    api = BookingsApi(base_url, response.json()["accessToken"], check_contract=False)
    ids, page = [], 1
    while True:
        response = api.list(page=page, limit=100)
        if response.status_code != 200:
            raise AssertionError(f"list {response.status_code} {response.text}")
        body = response.json()
        # Только брони этого владельца: чужую бронь уборка не тронет даже при утечке.
        ids += [item["id"] for item in body["items"] if item.get("ownerId") == user.id]
        if page >= body["totalPages"]:
            return ids
        page += 1


def _cleanup_user(base_url, cleanup_api, users_db, label, user):
    """Брони пользователя через API (admin), затем сам пользователь из MongoDB.

    Возвращает список проблем; при проблеме с бронями пользователь не удаляется,
    чтобы не оставить броней без владельца.
    """
    problems = []
    for booking_id in user.bookings:
        response = cleanup_api.delete(booking_id)
        if response.status_code != 204:
            problems.append(f"booking {booking_id}: {response.status_code} {response.text}")
    if isinstance(user.password, str) and isinstance(user.email, str):
        try:
            for booking_id in _own_bookings(base_url, user):
                response = cleanup_api.delete(booking_id)
                if response.status_code != 204:
                    problems.append(f"booking {booking_id}: {response.status_code}")
        except AssertionError as error:
            problems.append(f"cannot list bookings of user {user.id}: {error}")
    if problems:
        return [f"user {user.id} is kept: {problem}" for problem in problems]
    try:
        users_db.delete_test_user(user.id, label)
    except UnsafeDelete as error:
        return [f"user {user.id} is not deleted: {error}"]
    return []


@pytest.fixture
def created_users(base_url, cleanup_bookings_api, users_db):
    """Реестр пользователей теста (id из ответа 201) и их броней.

    После теста, в том числе упавшего: брони каждого пользователя удаляет admin
    через API, потом пользователь удаляется из MongoDB по точному _id
    (защита — db/users_db.py).
    """
    registry = CreatedUsers()
    yield registry
    problems = []
    for user in registry:
        problems += _cleanup_user(base_url, cleanup_bookings_api, users_db, registry.label, user)
    assert not problems, "User cleanup failed:\n" + "\n".join(problems)


@pytest.fixture
def register_api(base_url, created_users):
    """Клиент auth с реестром: каждый 201 на регистрацию попадает в уборку."""
    return AuthApi(base_url, created_users=created_users)


@dataclass
class NewUser:
    """Зарегистрированный и вошедший пользователь теста."""

    id: str
    email: str
    password: str
    name: str
    token: str
    bookings_api: BookingsApi


@pytest.fixture
def new_user(base_url, created_users):
    """Фабрика: новый пользователь (role user) с токеном и клиентом броней.

    Подготовка: контракт register / login здесь не проверяется — это делают
    тесты регистрации. Брони клиента bookings_api убирает реестр пользователей.
    """
    api = AuthApi(base_url, check_contract=False, created_users=created_users)

    def make():
        payload = user_payload(created_users)
        response = api.register(payload)
        assert response.status_code == 201, f"Cannot register a user: {response.text}"
        user_id = response.json()["id"]
        user = created_users.get(user_id)
        token = get_token(api, payload)
        bookings_api = BookingsApi(base_url, token, created_ids=user.bookings)
        return NewUser(
            user_id, payload["email"], payload["password"], payload["name"], token, bookings_api
        )

    return make
