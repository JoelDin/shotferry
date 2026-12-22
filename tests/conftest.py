import pytest
from fakes import FakeSource

from shotferry import importer


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOTFERRY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(importer, "FREE_MARGIN", 0)


def pytest_generate_tests(metafunc):
    """Every test that copies runs with one and with several files at once."""
    if metafunc.module.__name__ in ("test_importer", "test_parallel", "test_organize"):
        metafunc.fixturenames.append("at_once")
        metafunc.parametrize("at_once", [1, 4], ids=["one", "four"], indirect=True)


@pytest.fixture
def at_once(request, monkeypatch):
    monkeypatch.setattr(FakeSource, "parallel", request.param)
