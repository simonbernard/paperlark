"""Invitations to join a tenant, and whether the installation still needs its first user."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE invitations (
            tenant_id uuid NOT NULL DEFAULT paperlark_tenant() REFERENCES tenants (id) ON DELETE CASCADE,
            id uuid NOT NULL,
            email text NOT NULL CHECK (length(email) <= 254 AND email = lower(email)),
            token_hash text NOT NULL,
            invited_by uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL,
            PRIMARY KEY (tenant_id, id),
            UNIQUE (tenant_id, email),
            UNIQUE (tenant_id, token_hash),
            -- Removing a user also withdraws the invitations they created.
            FOREIGN KEY (tenant_id, invited_by) REFERENCES users (tenant_id, id) ON DELETE CASCADE
        )
    """)
    op.execute("ALTER TABLE invitations ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_rows ON invitations "
        "USING (tenant_id = paperlark_tenant()) WITH CHECK (tenant_id = paperlark_tenant())"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON invitations TO paperlark_app")
    # Onboarding asks before anyone is signed in, when row-level security hides every user.
    op.execute("""
        CREATE FUNCTION paperlark_has_users() RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
            SELECT EXISTS (SELECT 1 FROM users)
        $$
    """)


def downgrade() -> None:
    op.execute("DROP FUNCTION paperlark_has_users()")
    op.execute("DROP TABLE invitations")
