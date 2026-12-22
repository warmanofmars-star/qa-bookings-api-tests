"""Тесты механизма проверок (контракт, реестр, отложенная проверка): без стенда и сети.

Запуск: python -m pytest selftests. В testpaths не входят: обычный python -m pytest
гоняет только API-тесты из tests/.
"""

# pytester — встроенный плагин pytest: запуск pytest внутри теста на временных файлах.
pytest_plugins = ["pytester"]
