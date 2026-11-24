"""Encryption of stored credentials (app/core/secrets.py): which key is used, and the key the server makes itself."""

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core import secrets


@pytest.fixture(autouse=True)
def fresh_key_cache() -> Iterator[None]:
    secrets._server_key.cache_clear()
    yield
    secrets._server_key.cache_clear()


def use_settings(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    settings = SimpleNamespace(**{"env": "prod", "secrets_key": "", "secrets_dir": "", **values})
    monkeypatch.setattr(secrets, "get_settings", lambda: settings)


def test_production_without_a_key_makes_one_once_and_keeps_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    use_settings(monkeypatch, secrets_dir=str(tmp_path / "secrets"))
    stored = secrets.encrypt("ghp_token")
    key_file = tmp_path / "secrets" / secrets.KEY_FILE
    first_key = key_file.read_text()
    assert len(first_key) >= 60 and list((tmp_path / "secrets").iterdir()) == [key_file]  # no temporary file left

    secrets._server_key.cache_clear()  # a restart, or the other process: reads the same key
    assert secrets.decrypt(stored) == "ghp_token"
    assert key_file.read_text() == first_key


def test_a_set_key_wins_and_the_dev_key_is_only_for_dev(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    use_settings(monkeypatch, secrets_key="set-by-the-admin", secrets_dir=str(tmp_path))
    stored = secrets.encrypt("ghp_token")
    assert not (tmp_path / secrets.KEY_FILE).exists()  # nothing made when the key is set

    use_settings(monkeypatch, secrets_dir=str(tmp_path))  # key removed: a server key, which can't read it
    with pytest.raises(secrets.SecretUnreadable):
        secrets.decrypt(stored)

    use_settings(monkeypatch, env="dev")
    assert secrets.decrypt(secrets.encrypt("x")) == "x"


def test_another_process_made_the_key_first(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / secrets.KEY_FILE).write_text("made-by-the-worker\n")
    use_settings(monkeypatch, secrets_dir=str(tmp_path))
    assert secrets._server_key(str(tmp_path)) == "made-by-the-worker"
