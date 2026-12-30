"""Password verification and tenant-scoped sessions."""

import hashlib
import re
import secrets
from dataclasses import dataclass
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg_pool import ConnectionPool

from paperlark.core.errors import InvalidInput
from paperlark.db.tenancy import TenantPool

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


@dataclass(frozen=True)
class Principal:
    tenant_id: UUID
    user_id: UUID
    session_id: UUID
    email: str


def hash_password(password: str, salt: bytes | None = None) -> str:
    if not 12 <= len(password) <= 1024:
        raise InvalidInput("Password must be between 12 and 1024 characters", "invalid_password", min=12, max=1024)
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=32768, r=8, p=3, maxmem=128 * 1024 * 1024,
    )
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    algorithm, salt, expected = stored.split("$")
    if algorithm != "scrypt":
        raise ValueError("Unsupported password hash")
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=bytes.fromhex(salt),
        n=32768, r=8, p=3, maxmem=128 * 1024 * 1024,
    )
    return secrets.compare_digest(digest.hex(), expected)


_DUMMY_HASH = hash_password("not-a-real-password", bytes(16))


def normalize_email(value: str) -> str | None:
    """The email in its stored, lowercase form, or None if it is not a plausible address."""
    email = value.strip().lower()
    return email if len(email) <= 254 and EMAIL.fullmatch(email) else None


def require_email(value: str) -> str:
    normalized = normalize_email(value)
    if normalized is None:
        raise InvalidInput("Enter a valid email address", "invalid_email")
    return normalized


def insert_user(conn: Connection, email: str, password_hash: str) -> UUID:
    """Add a user to the tenant the connection is bound to."""
    user_id = uuid4()
    conn.execute(
        "INSERT INTO users (id, email, password_hash) VALUES (%s, %s, %s)",
        (user_id, email, password_hash),
    )
    return user_id


def create_user(pool: ConnectionPool, tenant_id: UUID, email: str, password: str) -> UUID:
    normalized = require_email(email)
    password_hash = hash_password(password)
    with TenantPool(pool, tenant_id).connection(timeout=5) as conn:
        return insert_user(conn, normalized, password_hash)


def create_session(
    conn: Connection, tenant_id: UUID, user_id: UUID, email: str, kind: str, label: str,
) -> tuple[str, Principal]:
    token = new_token(tenant_id)
    session_id = uuid4()
    conn.execute(
        """
        INSERT INTO sessions (id, user_id, token_hash, kind, label, expires_at)
        VALUES (%s, %s, %s, %s, %s,
                CASE WHEN %s = 'browser' THEN now() + interval '30 days' ELSE NULL END)
        """,
        (session_id, user_id, token_hash(token), kind, label, kind),
    )
    return token, Principal(tenant_id, user_id, session_id, email)


def count_failed_attempt(conn: Connection, user_id: UUID) -> None:
    """Five wrong passwords lock the account for 15 minutes."""
    conn.execute(
        """
        UPDATE users SET
            failed_attempts = CASE WHEN locked_until IS NOT NULL AND locked_until <= now()
                                   THEN 1 ELSE failed_attempts + 1 END,
            locked_until = CASE
                WHEN (CASE WHEN locked_until IS NOT NULL AND locked_until <= now()
                           THEN 1 ELSE failed_attempts + 1 END) >= 5
                THEN now() + interval '15 minutes' ELSE NULL END
        WHERE id = %s
        """,
        (user_id,),
    )


def login(
    pool: ConnectionPool, email: str, password: str, kind: str, label: str,
) -> tuple[str, Principal] | None:
    normalized = normalize_email(email)
    tenant_id = None
    if normalized is not None:
        with pool.connection(timeout=5) as conn:
            tenant_id = conn.execute(
                "SELECT paperlark_login_tenant(%s) AS tenant_id", (normalized,),
            ).fetchone()["tenant_id"]
    if tenant_id is None:
        verify_password(password, _DUMMY_HASH)
        return None

    result = None
    with TenantPool(pool, tenant_id).connection(timeout=5) as conn:
        user = conn.execute(
            "SELECT id, email, password_hash, locked_until > now() AS locked "
            "FROM users WHERE email = %s FOR UPDATE",
            (normalized,),
        ).fetchone()
        valid = verify_password(password, user["password_hash"] if user else _DUMMY_HASH)
        if user and not user["locked"]:
            if valid:
                conn.execute(
                    "UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = %s",
                    (user["id"],),
                )
                result = create_session(conn, tenant_id, user["id"], user["email"], kind, label)
            else:
                count_failed_attempt(conn, user["id"])
    return result


def new_token(tenant_id: UUID) -> str:
    return f"{tenant_id}.{secrets.token_urlsafe(32)}"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def token_tenant(token: str) -> UUID | None:
    """The tenant a well-formed session or invitation token names."""
    tenant_text, separator, secret = token.partition(".")
    if not separator or TOKEN.fullmatch(secret) is None:
        return None
    try:
        tenant_id = UUID(tenant_text)
    except ValueError:
        return None
    return tenant_id if str(tenant_id) == tenant_text else None


def authenticate_session(pool: ConnectionPool, token: str) -> Principal | None:
    tenant_id = token_tenant(token)
    if tenant_id is None:
        return None
    with TenantPool(pool, tenant_id).connection(timeout=5) as conn:
        row = conn.execute(
            """
            UPDATE sessions AS s SET last_used_at = now()
            FROM users AS u
            WHERE s.token_hash = %s AND s.user_id = u.id AND s.tenant_id = u.tenant_id
              AND (s.expires_at IS NULL OR s.expires_at > now())
            RETURNING s.id, s.user_id, u.email
            """,
            (token_hash(token),),
        ).fetchone()
    if row is None:
        return None
    return Principal(tenant_id, row["user_id"], row["id"], row["email"])
