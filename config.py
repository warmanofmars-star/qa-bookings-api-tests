import os

BASE_URL = os.getenv("BASE_URL", "http://localhost:8080")

ADMIN = {"email": "admin@qabookings.test", "password": "Admin123!"}
USER = {"email": "anna@qabookings.test", "password": "Anna123!"}
# Второй пользователь: чужие брони (BR-08). Учебная учётка из openapi.yaml.
OTHER_USER = {"email": "mark@qabookings.test", "password": "Mark123!"}
MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27018")
