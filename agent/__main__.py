"""Точка входа агента.

Работает в обоих вариантах запуска:
    python -m agent                    (из корня проекта)
    запуск файла agent/__main__.py     (кнопка Run в PyCharm)
"""

import sys
from pathlib import Path

if __package__ in (None, ""):
    # Файл запущен напрямую, а не как пакет: добавляем корень проекта
    # в sys.path, чтобы пакет `agent` находился и относительные импорты работали.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from agent.main import main
else:
    from .main import main

if __name__ == "__main__":
    main()
