"""First-user onboarding, invitations, and management of a tenant's users.

There are no roles: every user of a tenant may manage its users.
"""

import re
import unicodedata
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg_pool import ConnectionPool

from paperlark import auth
from paperlark.core.errors import InvalidInput, UserError
from paperlark.db import tenancy
from paperlark.db.tenancy import TenantPool
from paperlark.pipeline.profile import choose_language

INVITATION_DAYS = 7
# Serializes onboarding, so two visitors cannot both become the first user.
SETUP_LOCK = 7_204_511


class AccountError(UserError):
    pass


class SetupClosed(AccountError):
    def __init__(self) -> None:
        super().__init__("Paperlark is already set up. Sign in instead.", "setup_closed")


class EmailTaken(AccountError):
    def __init__(self) -> None:
        super().__init__("A user with this email already exists", "email_taken")


class InvitationInvalid(AccountError):
    def __init__(self) -> None:
        super().__init__("This invitation is invalid, expired, or already used", "invitation_invalid")


class NotFound(AccountError):
    pass


class NotAllowed(AccountError):
    pass


class ActorRemoved(AccountError):
    def __init__(self) -> None:
        super().__init__("Authentication required", "authentication_required")


def slug_for(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:63].rstrip("-") or "library"


def tenant_name(pool: TenantPool) -> str:
    with pool.connection(timeout=5) as conn:
        return conn.execute("SELECT name FROM tenants WHERE id = %s", (pool.tenant_id,)).fetchone()["name"]


def rename_tenant(pool: TenantPool, name: str) -> None:
    with pool.connection(timeout=5) as conn:
        conn.execute("UPDATE tenants SET name = %s WHERE id = %s", (_name(name), pool.tenant_id))


def _name(value: str) -> str:
    name = value.strip()
    if not 1 <= len(name) <= 255:
        raise InvalidInput("Enter a name of at most 255 characters", "invalid_name", max=255)
    return name


def setup_required(pool: ConnectionPool) -> bool:
    """Onboarding is open only while the installation has no user and at most one tenant."""
    with pool.connection(timeout=5) as conn:
        return conn.execute(
            "SELECT NOT paperlark_has_users() AND (SELECT count(*) FROM tenants) <= 1 AS required"
        ).fetchone()["required"]


def set_up(
    pool: ConnectionPool, data_root: Path, name: str, email: str, password: str, label: str,
    language: str | None = None,
) -> tuple[str, auth.Principal]:
    """Name the tenant, create the first user, and sign them in.

    A tenant created beforehand on the command line is taken over, with its data.
    `language` is the library's language, which is also the language of the interface.
    """
    name = _name(name)
    email = auth.require_email(email)
    password_hash = auth.hash_password(password)
    with pool.connection(timeout=5) as conn, conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (SETUP_LOCK,))
        tenants = conn.execute("SELECT id FROM tenants LIMIT 2").fetchall()
        if conn.execute("SELECT paperlark_has_users() AS found").fetchone()["found"] or len(tenants) > 1:
            raise SetupClosed
        if tenants:
            tenant_id = tenants[0]["id"]
            conn.execute("UPDATE tenants SET name = %s WHERE id = %s", (name, tenant_id))
        else:
            tenant_id = uuid4()
            conn.execute(
                "INSERT INTO tenants (id, slug, name) VALUES (%s, %s, %s)",
                (tenant_id, slug_for(name), name),
            )
        tenancy.create_data_dir(data_root, tenant_id)
        conn.execute("SELECT set_config(%s, %s, true)", (tenancy.SETTING, str(tenant_id)))
        user_id = auth.insert_user(conn, email, password_hash)
        if language is not None:
            choose_language(conn, language)
        return auth.create_session(conn, tenant_id, user_id, email, "browser", label)


def list_users(pool: TenantPool) -> list[dict]:
    with pool.connection(timeout=5) as conn:
        return conn.execute("SELECT id, email, created_at FROM users ORDER BY email").fetchall()


def remove_user(pool: TenantPool, actor_id: UUID, user_id: UUID) -> None:
    """Remove another user with their sessions and invitations.

    Nobody removes themselves, so a tenant always keeps at least one user.
    """
    if user_id == actor_id:
        raise NotAllowed("You cannot remove your own account", "cannot_remove_self")
    with pool.connection(timeout=5) as conn, conn.transaction():
        # Locking all users keeps two of them from removing each other at once.
        users = {row["id"] for row in conn.execute("SELECT id FROM users ORDER BY id FOR UPDATE")}
        if actor_id not in users:
            raise ActorRemoved
        if user_id not in users:
            raise NotFound("User not found", "user_not_found")
        conn.execute("DELETE FROM users WHERE id = %s", (user_id,))


def invite(pool: TenantPool, actor_id: UUID, email: str) -> tuple[str, dict]:
    """A new single-use invitation; it replaces an earlier one for the same email."""
    email = auth.require_email(email)
    token = auth.new_token(pool.tenant_id)
    try:
        with pool.connection(timeout=5) as conn:
            if conn.execute("SELECT paperlark_login_tenant(%s) AS id", (email,)).fetchone()["id"]:
                raise EmailTaken
            invitation = conn.execute(
                """
                INSERT INTO invitations (id, email, token_hash, invited_by, expires_at)
                VALUES (%s, %s, %s, %s, now() + make_interval(days => %s))
                ON CONFLICT (tenant_id, email) DO UPDATE SET
                    id = excluded.id, token_hash = excluded.token_hash,
                    invited_by = excluded.invited_by, created_at = now(),
                    expires_at = excluded.expires_at
                RETURNING id, email, created_at, expires_at
                """,
                (uuid4(), email, auth.token_hash(token), actor_id, INVITATION_DAYS),
            ).fetchone()
    except ForeignKeyViolation:
        raise ActorRemoved from None
    return token, invitation


def list_invitations(pool: TenantPool) -> list[dict]:
    with pool.connection(timeout=5) as conn:
        return conn.execute(
            "SELECT id, email, created_at, expires_at FROM invitations "
            "WHERE expires_at > now() ORDER BY email"
        ).fetchall()


def revoke_invitation(pool: TenantPool, invitation_id: UUID) -> None:
    with pool.connection(timeout=5) as conn:
        if conn.execute(
            "DELETE FROM invitations WHERE id = %s RETURNING id", (invitation_id,),
        ).fetchone() is None:
            raise NotFound("Invitation not found", "invitation_not_found")


def _invitation_pool(pool: ConnectionPool, token: str) -> TenantPool:
    tenant_id = auth.token_tenant(token)
    if tenant_id is None:
        raise InvitationInvalid
    return TenantPool(pool, tenant_id)


def read_invitation(pool: ConnectionPool, token: str) -> dict:
    """Who the invitation is for and which tenant it joins."""
    tenant = _invitation_pool(pool, token)
    with tenant.connection(timeout=5) as conn:
        invitation: dict[str, str | datetime] | None = conn.execute(
            """
            SELECT i.email, t.name AS tenant_name, i.expires_at
            FROM invitations AS i JOIN tenants AS t ON t.id = i.tenant_id
            WHERE i.token_hash = %s AND i.expires_at > now()
            """,
            (auth.token_hash(token),),
        ).fetchone()
    if invitation is None:
        raise InvitationInvalid
    return invitation


def accept_invitation(
    pool: ConnectionPool, token: str, password: str, label: str,
) -> tuple[str, auth.Principal]:
    """Use up the invitation, create the user with their own password, and sign them in."""
    read_invitation(pool, token)
    tenant = _invitation_pool(pool, token)
    password_hash = auth.hash_password(password)
    try:
        with tenant.connection(timeout=5) as conn, conn.transaction():
            invitation = conn.execute(
                "DELETE FROM invitations WHERE token_hash = %s AND expires_at > now() RETURNING email",
                (auth.token_hash(token),),
            ).fetchone()
            if invitation is None:
                raise InvitationInvalid
            user_id = auth.insert_user(conn, invitation["email"], password_hash)
            return auth.create_session(
                conn, tenant.tenant_id, user_id, invitation["email"], "browser", label,
            )
    except UniqueViolation:
        raise EmailTaken from None


def change_password(pool: TenantPool, principal: auth.Principal, current: str, new: str) -> None:
    """Set a new password and end every other session of the user."""
    password_hash = auth.hash_password(new)
    with pool.connection(timeout=5) as conn:
        user = conn.execute(
            "SELECT password_hash, locked_until > now() AS locked FROM users WHERE id = %s FOR UPDATE",
            (principal.user_id,),
        ).fetchone()
        if user is None:
            raise ActorRemoved
        valid = auth.verify_password(current, user["password_hash"]) and not user["locked"]
        if valid:
            conn.execute(
                "UPDATE users SET password_hash = %s, failed_attempts = 0, locked_until = NULL "
                "WHERE id = %s",
                (password_hash, principal.user_id),
            )
            conn.execute(
                "DELETE FROM sessions WHERE user_id = %s AND id <> %s",
                (principal.user_id, principal.session_id),
            )
        elif not user["locked"]:
            auth.count_failed_attempt(conn, principal.user_id)
    # Raised after the transaction, so that the failed attempt is counted.
    if not valid:
        raise NotAllowed(
            "The current password is incorrect, or the account is temporarily locked",
            "current_password_incorrect",
        )


def reset_password(pool: ConnectionPool, email: str, password: str) -> None:
    """The operator's recovery: set a password, unlock the account, and end its sessions."""
    email = auth.require_email(email)
    password_hash = auth.hash_password(password)
    with pool.connection(timeout=5) as conn:
        tenant_id = conn.execute("SELECT paperlark_login_tenant(%s) AS id", (email,)).fetchone()["id"]
    if tenant_id is None:
        raise NotFound("User not found", "user_not_found")
    with TenantPool(pool, tenant_id).connection(timeout=5) as conn, conn.transaction():
        user = conn.execute(
            "UPDATE users SET password_hash = %s, failed_attempts = 0, locked_until = NULL "
            "WHERE email = %s RETURNING id",
            (password_hash, email),
        ).fetchone()
        if user is None:
            raise NotFound("User not found", "user_not_found")
        conn.execute("DELETE FROM sessions WHERE user_id = %s", (user["id"],))
