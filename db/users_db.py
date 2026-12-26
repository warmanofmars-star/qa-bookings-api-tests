"""Пользователи в MongoDB: чтение и защищённое удаление созданных тестом.

Удаления пользователей в API нет, поэтому уборка удаляет документ из базы —
единственная запись тестов в MongoDB. Удаляется ровно один документ по точному
_id, и только если:
- имя базы начинается с qa_bookings_ (база стенда из GET /api/info);
- документ с этим _id есть;
- его e-mail — на тестовом домене и с меткой своего теста.
Иначе — UnsafeDelete, в базе ничего не меняется. Удаления по маске нет.
"""

import re

from bson import ObjectId
from bson.errors import InvalidId

from api.auth_api import TEST_DOMAIN

DB_PREFIX = "qa_bookings_"
LABEL = re.compile(r"[a-z0-9]{8,}")


class UnsafeDelete(Exception):
    """Удаление отклонено защитой: документ не наш или база не та."""


def is_test_email(email, label):
    """e-mail вида <префикс>.<метка>@auth.autotest.qa с меткой label."""
    if not isinstance(email, str) or not LABEL.fullmatch(label or ""):
        return False
    pattern = rf"[a-z0-9-]+\.{re.escape(label)}@{re.escape(TEST_DOMAIN)}"
    return re.fullmatch(pattern, email) is not None


class UsersDb:
    """Коллекция users базы тестируемой сборки."""

    def __init__(self, database):
        self.database = database
        self.collection = database["users"]

    def find_by_id(self, user_id):
        """Документ пользователя по id из ответа API или None."""
        return self.collection.find_one({"_id": ObjectId(user_id)})

    def find_by_email(self, email):
        """Все документы с этим e-mail: по контракту их не больше одного."""
        return list(self.collection.find({"email": email}))

    def count(self):
        return self.collection.count_documents({})

    def delete_test_user(self, user_id, label):
        """Удаляет одного пользователя теста по точному _id; иначе UnsafeDelete."""
        name = self.database.name
        if not name.startswith(DB_PREFIX):
            raise UnsafeDelete(f"database {name!r} is not a {DB_PREFIX}* database")
        try:
            object_id = ObjectId(user_id)
        except (InvalidId, TypeError):
            raise UnsafeDelete(f"{user_id!r} is not an ObjectId") from None
        document = self.collection.find_one({"_id": object_id})
        if document is None:
            raise UnsafeDelete(f"user {user_id} is not in {name}.users")
        email = document.get("email")
        if not is_test_email(email, label):
            raise UnsafeDelete(
                f"user {user_id} has e-mail {email!r}: not a test e-mail with label {label!r}"
            )
        # e-mail и в фильтре: документ не подменится между чтением и удалением.
        result = self.collection.delete_one({"_id": object_id, "email": email})
        if result.deleted_count != 1:
            raise UnsafeDelete(f"user {user_id}: deleted {result.deleted_count} documents")
