"""Consistent online backup of the SQLite databases and model registry.

    python -m scripts.backup  [destination_dir]
"""
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from app.config import get_settings

s = get_settings()
dest = Path(sys.argv[1] if len(sys.argv) > 1 else s.data_dir / "backups") / datetime.now().strftime("%Y%m%d-%H%M%S")
dest.mkdir(parents=True, exist_ok=True)
for db in (s.sqlite_path, s.market_db_path):
    if db.exists():
        src = sqlite3.connect(db)
        dst = sqlite3.connect(dest / db.name)
        src.backup(dst)  # safe while the app is running (WAL)
        dst.close()
        src.close()
if s.models_dir.exists():
    shutil.copytree(s.models_dir, dest / "models")
print("backup written to", dest)
