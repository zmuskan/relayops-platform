"""The demo must report a failed step plainly, also when the MCP client groups the error."""

import pytest
from pydantic import SecretStr

from relayops.core.config import Settings
from relayops.demo import phase5


@pytest.mark.parametrize("grouped", [False, True])
def test_failed_step_is_reported_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], grouped: bool
) -> None:
    async def fail(*_: object) -> None:
        error = phase5.DemoFailed("step went wrong")
        raise ExceptionGroup("client", [ExceptionGroup("task", [error])]) if grouped else error

    secret = SecretStr("x")
    settings = Settings(
        _env_file=None,
        owner_database_url=SecretStr("postgresql://o:x@localhost:1/x"),
        relay_app_password=secret,
        relay_readonly_password=secret,
        relay_tools_password=secret,
        relay_approver_password=secret,
    )
    monkeypatch.setattr(phase5, "load_settings", lambda: settings)
    monkeypatch.setattr(phase5, "walk_through", fail)

    assert phase5.main() == 1
    assert "UNEXPECTED RESULT: step went wrong" in capsys.readouterr().err
