import importlib
import sys
from pathlib import Path

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.sqlite"
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("KANBAN_DB", str(db_path))
    monkeypatch.setenv("KANBAN_UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("KANBAN_CORS_ORIGINS", "*")
    monkeypatch.setenv("KANBAN_MAX_BODY_MB", "50")

    backend_dir = str(Path(__file__).resolve().parents[1])
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)

    sys.modules.pop("app", None)
    import app as app_module
    importlib.reload(app_module)

    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as c:
        yield c
