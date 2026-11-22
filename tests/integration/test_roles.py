from collections.abc import Callable

import pytest
from sqlalchemy import Engine, text

from relayops.db.roles import EXECUTOR_ROLE, RUNTIME_LOGIN_ROLES

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("role", RUNTIME_LOGIN_ROLES)
def test_each_login_role_can_connect(role_engine: Callable[[str], Engine], role: str) -> None:
    with role_engine(role).connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar_one() == role


def test_executor_role_cannot_login(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        can_login = conn.execute(
            text("SELECT rolcanlogin FROM pg_roles WHERE rolname = :role"),
            {"role": EXECUTOR_ROLE},
        ).scalar_one()

    assert can_login is False


@pytest.mark.parametrize("role", [*RUNTIME_LOGIN_ROLES, EXECUTOR_ROLE])
def test_runtime_roles_have_no_elevated_attributes(owner_engine: Engine, role: str) -> None:
    with owner_engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls "
                "FROM pg_roles WHERE rolname = :role"
            ),
            {"role": role},
        ).one()

    assert tuple(row) == (False, False, False, False)
