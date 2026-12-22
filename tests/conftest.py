import pytest

from shotferry import importer


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTFERRY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(importer, "FREE_MARGIN", 0)
