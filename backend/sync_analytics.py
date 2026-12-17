"""Копирует data/analytics.py (Jan-ky) в backend/analytics.py без изменений.
Нужно, потому что Vercel собирает только папку backend. Сам data/analytics.py не редактируем.
Запуск: python sync_analytics.py"""
import shutil
from pathlib import Path

root = Path(__file__).resolve().parent
shutil.copyfile(root.parent / "data" / "analytics.py", root / "analytics.py")
print("backend/analytics.py обновлён из data/analytics.py")
