"""Защита уборки пользователей (db/users_db.py) и реестр 201 (api/auth_api.py): без стенда."""

import pytest
from bson import ObjectId

from api import auth_api as auth_module
from api.auth_api import AuthApi, CreatedUsers
from db.users_db import UnsafeDelete, UsersDb, is_test_email
from selftests.fakes import response

LABEL = "0123456789ab"
OUR_EMAIL = f"u1.{LABEL}@auth.autotest.qa"


class FakeCollection:
    """Коллекция в памяти; массовые операции запрещены — их вызов роняет тест."""

    def __init__(self, documents):
        self.documents = {document["_id"]: dict(document) for document in documents}

    def _matches(self, document, query):
        return all(document.get(key) == value for key, value in query.items())

    def find_one(self, query):
        found = [doc for doc in self.documents.values() if self._matches(doc, query)]
        return dict(found[0]) if found else None

    def delete_one(self, query):
        assert set(query) <= {"_id", "email"} and "_id" in query, f"Unsafe filter {query}"
        document = self.find_one(query)
        if document is not None:
            del self.documents[document["_id"]]

        class Result:
            deleted_count = 0 if document is None else 1

        return Result()

    def count_documents(self, query):
        return len(self.documents)

    def delete_many(self, query):
        raise AssertionError("delete_many must never be called")

    def drop(self):
        raise AssertionError("drop must never be called")


class FakeDatabase:
    def __init__(self, name, documents):
        self.name = name
        self.users = FakeCollection(documents)

    def __getitem__(self, collection):
        assert collection == "users", collection
        return self.users


def user(email):
    return {"_id": ObjectId(), "email": email, "name": "Someone", "role": "user"}


@pytest.fixture
def ours():
    return user(OUR_EMAIL)


@pytest.fixture
def anna():
    return user("anna@qabookings.test")


def test_own_user_is_deleted(ours, anna):
    database = FakeDatabase("qa_bookings_v3", [ours, anna])

    UsersDb(database).delete_test_user(str(ours["_id"]), LABEL)

    assert list(database.users.documents) == [anna["_id"]]


@pytest.mark.parametrize(
    "email",
    [
        "anna@qabookings.test",
        "admin@qabookings.test",
        f"u1.{LABEL}@auth.autotest.qa.evil.com",  # домен лишь начинается как наш
        f"u1.{LABEL}@other.autotest.qa",
        "u1.ffffffffffff@auth.autotest.qa",  # наш домен, чужая метка
        f"u1.{LABEL}x@auth.autotest.qa",  # метка — только часть
        f"U1.{LABEL}@AUTH.AUTOTEST.QA",
        None,
    ],
)
def test_foreign_email_is_not_deleted(email):
    foreign = user(email)
    database = FakeDatabase("qa_bookings_v3", [foreign])

    with pytest.raises(UnsafeDelete, match="not a test e-mail"):
        UsersDb(database).delete_test_user(str(foreign["_id"]), LABEL)

    assert foreign["_id"] in database.users.documents


@pytest.mark.parametrize("name", ["production", "admin", "bookings_qa_bookings_", "qa_booking"])
def test_foreign_database_is_not_touched(ours, name):
    database = FakeDatabase(name, [ours])

    with pytest.raises(UnsafeDelete, match="database"):
        UsersDb(database).delete_test_user(str(ours["_id"]), LABEL)

    assert ours["_id"] in database.users.documents


@pytest.mark.parametrize("user_id", [str(ObjectId()), "not-an-id", None, ""])
def test_unknown_id_deletes_nothing(ours, anna, user_id):
    database = FakeDatabase("qa_bookings_v3_rc", [ours, anna])

    with pytest.raises(UnsafeDelete):
        UsersDb(database).delete_test_user(user_id, LABEL)

    assert len(database.users.documents) == 2


@pytest.mark.parametrize("label", ["", "short", None, "a.b*c+d.e"])
def test_bad_label_matches_nothing(label):
    assert not is_test_email(f"u1.{label}@auth.autotest.qa", label)


def test_registry_emails_are_unique_and_deletable():
    registry = CreatedUsers(LABEL)
    emails = [registry.email() for _ in range(3)]

    assert len(set(emails)) == 3
    assert all(is_test_email(email, LABEL) for email in emails)


@pytest.mark.parametrize("status", [201, 400, 409])
def test_registry_takes_id_only_from_201(monkeypatch, status):
    """id из 201 — в реестре до проверки контракта, даже с телом не по схеме."""
    body = {"id": "c" * 24, "unexpected": "field"}
    fake = response(status, body, method="POST", path="/api/auth/register")
    monkeypatch.setattr(auth_module.requests, "post", lambda *args, **kwargs: fake)
    registry = CreatedUsers(LABEL)
    api = AuthApi("http://stand.invalid", check_contract=False, created_users=registry)

    api.register({"email": OUR_EMAIL, "password": "Secret-1"})

    expected = [("c" * 24, OUR_EMAIL, "Secret-1")] if status == 201 else []
    assert [(item.id, item.email, item.password) for item in registry] == expected
