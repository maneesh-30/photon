"""Login tokens must never be signed with a key that is printed in the source."""
import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.fixture(autouse=True)
def no_settings_from_this_machine(monkeypatch):
    for name in ("SECRET_KEY", "JWT_SECRET_KEY", "APP_ENV"):
        monkeypatch.delenv(name, raising=False)


def test_the_login_key_follows_the_secret_key():
    one, two = (Settings(_env_file=None, secret_key=k) for k in ("first", "second"))
    assert one.jwt_secret_key != two.jwt_secret_key
    assert "first" not in one.jwt_secret_key


def test_a_login_key_of_its_own_is_respected():
    assert Settings(_env_file=None, JWT_SECRET_KEY="mine").jwt_secret_key == "mine"


@pytest.mark.parametrize("weak", ["", "changeme"])
def test_production_refuses_to_start_without_a_secret(weak):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_env="production", secret_key=weak)
