import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("APP_TESTING", "1")
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="ai-modules-test-"))
os.environ.setdefault("SEED_KEYLESS_PROVIDERS", "0")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.db import init_db  # noqa: E402

init_db()
