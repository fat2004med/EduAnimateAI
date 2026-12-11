"""Create the data folders and the SQLite database (run by setup.bat)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import DATA_DIR, SUBDIRS, ensure_dirs  # noqa: E402
from app.database import DB_PATH, init_db  # noqa: E402

if __name__ == "__main__":
    ensure_dirs()
    init_db()
    print(f"Data folder : {DATA_DIR}")
    print(f"Sub-folders : {', '.join(SUBDIRS)}")
    print(f"Database    : {DB_PATH}")
