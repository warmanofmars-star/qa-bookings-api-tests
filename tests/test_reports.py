"""§7: асинхронные отчёты — заказ, ожидание, CSV; BR-08, BR-09, BR-11, §8.

Брони набора создаются один раз на модуль ДО заказа отчётов: момент среза данных
(заказ или готовность) спецификация не определяет. В наборе: три брони anna
(pending / confirmed / cancelled, standard / deluxe / suite, имена с запятой,
кавычками и кириллицей), бронь mark и бронь anna, удалённая admin до заказа.

Удаления отчётов в API нет, поэтому отчёты, которые только читаются, заказываются
один раз на модуль и по требованию (кэш по зрителю и фильтру). Свой отчёт заказывают
только тесты жизненного цикла: им нужен свежий статус processing.

Подготовка (брони, заказ и ожидание общих отчётов) — без проверки контракта;
контракт проверяют клиенты в самих тестах. Чужие и удалённые другими тестами брони
в отчёте могут быть: тесты проверяют только брони набора.
"""

import uuid
from datetime import datetime
from urllib.parse import urlparse

import pytest

from api.auth_api import AuthApi
from api.bookings_api import BookingsApi, CreatedIds
from api.reports_api import NO_BODY, ReportsApi
from config import ADMIN, BASE_URL, OTHER_USER, USER
from data.builders import booking_payload_at, category_slot
from utils.assertions import assert_error
from utils.contract import describe_response
from utils.report_csv import (
    HEADER,
    ExpectedRow,
    assert_absent,
    assert_row,
    parse_report,
    report_text,
)

pytestmark = pytest.mark.br("§7")

ACCOUNTS = {"anna": USER, "mark": OTHER_USER, "admin": ADMIN}
STATUSES = ("pending", "confirmed", "cancelled")
REPORT_BODY = {"type": "bookings", "format": "csv"}  # пример all из openapi.yaml

# Брони anna: ключ → (статус, категория, имя без метки).
ANNA_PLAN = {
    "comma": ("pending", "standard", "Comma, Guest"),
    "quotes": ("confirmed", "deluxe", 'Quote "Q" Guest'),
    "cyrillic": ("cancelled", "suite", "Кириллица Ёлкина"),
}
NIGHTS = {"comma": 1, "quotes": 3, "cyrillic": 2}


def login(credentials):
    response = AuthApi(BASE_URL, check_contract=False).login(credentials)
    assert response.status_code == 200, response.text
    return response.json()["accessToken"]


@pytest.fixture(scope="module")
def tokens():
    return {who: login(credentials) for who, credentials in ACCOUNTS.items()}


@pytest.fixture
def reports(tokens):
    """Клиенты отчётов с проверкой контракта: для операций под тестом."""
    return {who: ReportsApi(BASE_URL, token) for who, token in tokens.items()}


def create_booking(client, payload, status, setter):
    """Бронь в нужном статусе: confirmed ставит admin, cancelled — владелец (BR-06)."""
    response = client.create(payload)
    assert response.status_code == 201, f"Cannot create a booking: {response.text}"
    booking_id = response.json()["id"]
    if status != "pending":
        response = setter.change_status(booking_id, status)
        assert response.status_code == 200, f"Cannot set {status}: {response.text}"
    return ExpectedRow(
        id=booking_id,
        name=payload["name"],
        email=payload["email"],
        room_number=payload["roomNumber"],
        check_in=payload["checkIn"],
        check_out=payload["checkOut"],
        guests=payload["guests"],
        status=status,
    )


def payload_for(category, nights, name):
    return {**booking_payload_at(*category_slot(category, nights)), "name": name}


@pytest.fixture(scope="module")
def booking_set(tokens):
    """Брони набора: {"comma", "quotes", "cyrillic", "mark", "deleted"} → ExpectedRow.

    Уборка от имени admin — и при падении подготовки.
    """
    registry = CreatedIds()
    clients = {
        who: BookingsApi(BASE_URL, token, check_contract=False, created_ids=registry)
        for who, token in tokens.items()
    }
    tag = f"Rprt{uuid.uuid4().hex[:10]}"
    try:
        bookings = {}
        for key, (status, category, name) in ANNA_PLAN.items():
            setter = clients["admin"] if status == "confirmed" else clients["anna"]
            payload = payload_for(category, NIGHTS[key], f"{name} {tag}")
            bookings[key] = create_booking(clients["anna"], payload, status, setter)
        mark_payload = payload_for("standard", 2, f"Mark Guest {tag}")
        bookings["mark"] = create_booking(clients["mark"], mark_payload, "pending", None)
        # BR-09: удалена до заказа отчётов — её нет ни в одном отчёте модуля.
        deleted_payload = payload_for("standard", 2, f"Deleted Guest {tag}")
        bookings["deleted"] = create_booking(clients["anna"], deleted_payload, "pending", None)
        response = clients["admin"].delete(bookings["deleted"].id)
        assert response.status_code == 204, f"Cannot delete a booking: {response.text}"
        yield bookings
    finally:
        not_deleted = []
        for booking_id in registry:
            response = clients["admin"].delete(booking_id)
            if response.status_code != 204:
                not_deleted.append(f"{booking_id}: {response.status_code} {response.text}")
        assert not not_deleted, f"Cleanup failed: {not_deleted}"


@pytest.fixture(scope="module")
def ready_report(tokens, booking_set):
    """Фабрика: готовый отчёт (тело статуса ready) зрителя с фильтром статуса или без.

    Отчёт заказывается при первом запросе и переиспользуется в модуле. Ошибка
    заказа или ожидания тоже запоминается: следующие тесты не заказывают новый
    отчёт и не ждут его ещё 30 с, а падают с той же причиной.
    """
    cache = {}

    def order(viewer, status):
        api = ReportsApi(BASE_URL, tokens[viewer], check_contract=False)
        body = dict(REPORT_BODY, filters={"status": status}) if status else REPORT_BODY
        response = api.create(body)
        assert response.status_code == 202, f"Cannot order a report.\n{describe_response(response)}"
        return api.wait_ready(response.json()["id"])

    def get(viewer, status=None):
        key = (viewer, status)
        if key not in cache:
            try:
                cache[key] = order(viewer, status)
            except AssertionError as error:
                cache[key] = error
        if isinstance(cache[key], AssertionError):
            raise AssertionError(f"Report of {viewer} is not available: {cache[key]}")
        return cache[key]

    return get


def download_csv(api, report_id):
    """Скачивание и разбор CSV; при провале — запрос и ответ."""
    response = api.download(report_id)
    assert response.status_code == 200, f"Expected status 200.\n{describe_response(response)}"
    try:
        return parse_report(report_text(response))
    except AssertionError as error:
        raise AssertionError(f"{error}\n{describe_response(response)}") from None


def where(viewer, report, status=None):
    shown = f", filters.status {status}" if status else ""
    return f"\n(report {report['id']} of {viewer}{shown})"


# --- 1. Жизненный цикл ------------------------------------------------------------------


def test_report_lifecycle(reports):
    api = reports["anna"]

    response = api.create(REPORT_BODY)

    assert response.status_code == 202, f"Expected status 202.\n{describe_response(response)}"
    created = response.json()
    report_id = created["id"]
    assert created["status"] == "processing", response.text
    assert (created["type"], created["format"]) == ("bookings", "csv"), response.text
    assert "readyAt" not in created and "downloadUrl" not in created, (
        f"readyAt / downloadUrl before ready: {response.text}"
    )
    location = response.headers.get("Location")
    assert location, f"No Location header.\n{describe_response(response)}"
    assert urlparse(api.url(location)).path == f"/api/reports/{report_id}", (
        f"Location {location!r} does not lead to report {report_id}"
    )

    # Сразу после заказа отчёт ещё не готов (§7).
    not_ready = api.download(report_id)
    assert_error(not_ready, 409, "REPORT_NOT_READY")

    by_location = api.get_url(location)
    assert by_location.status_code == 200, describe_response(by_location)
    assert by_location.json()["id"] == report_id, by_location.text

    ready = api.wait_ready(report_id)
    assert ready["id"] == report_id, ready
    assert ready.get("readyAt") and ready.get("downloadUrl"), f"No readyAt / downloadUrl: {ready}"
    created_at = datetime.fromisoformat(ready["createdAt"])
    assert datetime.fromisoformat(ready["readyAt"]) >= created_at, f"readyAt < createdAt: {ready}"
    file = api.download_url(ready["downloadUrl"])
    assert file.status_code == 200, f"Download by downloadUrl failed.\n{describe_response(file)}"


def test_report_without_body_uses_defaults(reports, booking_set):
    api = reports["anna"]

    response = api.create(NO_BODY)

    assert response.status_code == 202, f"Expected status 202.\n{describe_response(response)}"
    ready = api.wait_ready(response.json()["id"])
    assert (ready["type"], ready["format"]) == ("bookings", "csv"), ready
    # Без фильтра: брони anna всех статусов.
    report = download_csv(api, ready["id"])
    for key in ANNA_PLAN:
        assert booking_set[key].id in report.ids(), (
            f"{key} booking {booking_set[key].id} is not in the report{where('anna', ready)}"
        )


# --- 2. Файл ----------------------------------------------------------------------------


@pytest.mark.parametrize("viewer", ["anna", "admin"])
def test_report_file_format(reports, ready_report, viewer):
    ready = ready_report(viewer)

    response = reports[viewer].download(ready["id"])

    assert response.status_code == 200, f"Expected status 200.\n{describe_response(response)}"
    content_type = response.headers.get("Content-Type", "").split(";")[0].strip()
    assert content_type == "text/csv", (
        f"Content-Type {content_type!r}.\n{describe_response(response)}"
    )
    assert response.headers.get("Content-Disposition"), (
        f"No Content-Disposition.\n{describe_response(response)}"
    )
    report = parse_report(report_text(response))
    assert report.header == HEADER, f"CSV header {report.header}, expected {HEADER}"
    status = reports[viewer].get(ready["id"])
    assert status.status_code == 200, describe_response(status)
    assert status.json()["rows"] == len(report.rows), (
        f"rows is {status.json()['rows']}, the file has {len(report.rows)} data rows"
        f"{where(viewer, ready)}"
    )


ROW_CASES = [("anna", key) for key in ANNA_PLAN] + [("admin", key) for key in (*ANNA_PLAN, "mark")]


@pytest.mark.parametrize(("viewer", "key"), ROW_CASES, ids=[f"{v}-{k}" for v, k in ROW_CASES])
def test_report_row_matches_booking(reports, ready_report, booking_set, viewer, key):
    ready = ready_report(viewer)

    report = download_csv(reports[viewer], ready["id"])

    assert_row(report, booking_set[key], where(viewer, ready))


# --- 3. BR-08: видимые брони ------------------------------------------------------------


@pytest.mark.br("BR-08")
def test_user_report_has_only_own_bookings(reports, ready_report, booking_set):
    ready = ready_report("anna")

    report = download_csv(reports["anna"], ready["id"])

    ids = report.ids()
    for key in ANNA_PLAN:
        assert booking_set[key].id in ids, (
            f"anna's {key} booking {booking_set[key].id} is not in her report{where('anna', ready)}"
        )
    assert_absent(report, booking_set["mark"].id, "mark's booking, BR-08", where("anna", ready))


@pytest.mark.br("BR-08")
def test_admin_report_has_bookings_of_all_users(reports, ready_report, booking_set):
    ready = ready_report("admin")

    report = download_csv(reports["admin"], ready["id"])

    ids = report.ids()
    missing = [key for key in (*ANNA_PLAN, "mark") if booking_set[key].id not in ids]
    assert not missing, f"Bookings {missing} are not in admin's report{where('admin', ready)}"


# --- 4. filters.status ------------------------------------------------------------------


@pytest.mark.parametrize("status", STATUSES)
def test_status_filter(reports, ready_report, booking_set, status):
    ready = ready_report("anna", status)

    report = download_csv(reports["anna"], ready["id"])

    place = where("anna", ready, status)
    other = [row["id"] for row in report.rows if row["status"] != status]
    assert not other, f"Rows with another status than {status}: {other}{place}"
    for key, (planned, _, _) in ANNA_PLAN.items():
        if planned == status:
            assert booking_set[key].id in report.ids(), (
                f"{status} booking {booking_set[key].id} is not in the report{place}"
            )
        else:
            assert_absent(report, booking_set[key].id, f"status {planned}", place)


# --- 5. BR-09: удалённая бронь ----------------------------------------------------------


# Удалённая бронь была pending: отчёт anna с фильтром pending — уже заказанный в test_status_filter.
DELETED_CASES = [("anna", None), ("admin", None), ("anna", "pending")]


@pytest.mark.br("BR-09")
@pytest.mark.parametrize(
    ("viewer", "status"), DELETED_CASES, ids=["anna", "admin", "anna-pending-filter"]
)
def test_deleted_booking_is_not_in_report(reports, ready_report, booking_set, viewer, status):
    ready = ready_report(viewer, status)

    report = download_csv(reports[viewer], ready["id"])

    assert_absent(
        report,
        booking_set["deleted"].id,
        "deleted by admin before the order, BR-09",
        where(viewer, ready, status),
    )


# --- 6. Доступ --------------------------------------------------------------------------


@pytest.mark.parametrize("client", ["anonymous", "invalid-token"])
@pytest.mark.parametrize("operation", ["create", "get", "download"])
def test_report_requires_token(ready_report, invalid_token, client, operation):
    api = ReportsApi(BASE_URL, invalid_token if client == "invalid-token" else None)

    if operation == "create":
        response = api.create(REPORT_BODY)
    else:
        # Существующий отчёт anna: 401 — до поиска отчёта.
        response = getattr(api, operation)(ready_report("anna")["id"])

    assert_error(response, 401, "UNAUTHORIZED")


@pytest.mark.br("BR-11")
@pytest.mark.parametrize("operation", ["get", "download"])
def test_missing_report_is_not_found(reports, operation):
    missing_id = uuid.uuid4().hex[:24]  # формат id верный, отчёта нет

    response = getattr(reports["anna"], operation)(missing_id)

    assert_error(response, 404, "NOT_FOUND")


# Q3 (COVERAGE.md): код для чужого отчёта не определён, но по BR-08 брони anna
# mark получить не должен. Принимаем 403 или 404, фактический код — в user_properties.
FOREIGN_REPORT = {403: "FORBIDDEN", 404: "NOT_FOUND"}


@pytest.mark.br("BR-08")
@pytest.mark.parametrize("operation", ["get", "download"])
def test_foreign_report_is_not_given(request, reports, ready_report, booking_set, operation):
    report_id = ready_report("anna")["id"]

    response = getattr(reports["mark"], operation)(report_id)

    request.node.user_properties.append(("foreign_report_status", response.status_code))
    leaked = [key for key in ANNA_PLAN if booking_set[key].id in response.text]
    assert response.status_code in FOREIGN_REPORT and not leaked, (
        f"mark gets anna's report: expected 403 or 404, got {response.status_code}; "
        f"anna's bookings in the body: {leaked}.\n{describe_response(response)}"
    )
    assert_error(response, response.status_code, FOREIGN_REPORT[response.status_code])


# --- 7. Неверный запрос -----------------------------------------------------------------

# Поле в details проверяем только для type и format: имя вложенного поля
# (filters.status или status) спецификация не определяет.
INVALID_REQUESTS = [
    pytest.param({**REPORT_BODY, "type": "rooms"}, ["type"], id="type"),
    pytest.param({**REPORT_BODY, "format": "pdf"}, ["format"], id="format"),
    pytest.param({**REPORT_BODY, "filters": {"status": "archived"}}, None, id="filters-status"),
]


@pytest.mark.br("BR-11")
@pytest.mark.parametrize(("body", "fields"), INVALID_REQUESTS)
def test_invalid_report_request_is_rejected(reports, body, fields):
    response = reports["anna"].create(body)

    assert_error(response, 400, "VALIDATION_ERROR", fields)
