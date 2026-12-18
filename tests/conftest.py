from __future__ import annotations

import pytest

from app import auth as auth_mod
from app import ratelimit


@pytest.fixture(autouse=True)
def _reset_process_limits():
    ratelimit.reset_rate_limits()
    auth_mod.reset_login_throttle()
    yield
    ratelimit.reset_rate_limits()
    auth_mod.reset_login_throttle()
