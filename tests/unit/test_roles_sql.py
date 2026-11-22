from relayops.db.roles import EXECUTOR_ROLE, RUNTIME_LOGIN_ROLES, role_statements

PASSWORDS = {role: f"pw-{role}" for role in RUNTIME_LOGIN_ROLES}


def rendered(existing: set[str], passwords: dict[str, str] = PASSWORDS) -> list[str]:
    return [statement.as_string(None) for statement in role_statements(passwords, existing)]


def test_missing_roles_are_created_with_login_and_password() -> None:
    statements = rendered(existing=set())

    for role in RUNTIME_LOGIN_ROLES:
        assert f"CREATE ROLE \"{role}\" LOGIN PASSWORD 'pw-{role}'" in statements


def test_existing_roles_always_get_password_reapplied() -> None:
    statements = rendered(existing={*RUNTIME_LOGIN_ROLES, EXECUTOR_ROLE})

    for role in RUNTIME_LOGIN_ROLES:
        assert f"ALTER ROLE \"{role}\" WITH LOGIN PASSWORD 'pw-{role}'" in statements
    assert not any(statement.startswith("CREATE ROLE") for statement in statements)


def test_executor_role_is_nologin() -> None:
    assert f'CREATE ROLE "{EXECUTOR_ROLE}" NOLOGIN' in rendered(existing=set())
    assert f'ALTER ROLE "{EXECUTOR_ROLE}" WITH NOLOGIN' in rendered(existing={EXECUTOR_ROLE})


def test_passwords_are_quoted_as_literals() -> None:
    passwords = {**PASSWORDS, "relay_app": "it's; DROP TABLE x; --"}

    statements = rendered(existing=set(), passwords=passwords)

    assert "CREATE ROLE \"relay_app\" LOGIN PASSWORD 'it''s; DROP TABLE x; --'" in statements


def test_public_schema_create_is_revoked_and_usage_granted() -> None:
    statements = rendered(existing=set())

    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in statements
    for role in RUNTIME_LOGIN_ROLES:
        assert f'GRANT USAGE ON SCHEMA public TO "{role}"' in statements
