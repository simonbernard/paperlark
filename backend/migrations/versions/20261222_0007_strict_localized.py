from alembic import op

revision = "20261222_0007"
down_revision = "20261222_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A missing language made the check NULL, which a CHECK constraint accepts.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION paperlark_localized(value jsonb) RETURNS boolean
        LANGUAGE sql IMMUTABLE AS $$
            SELECT coalesce(
                jsonb_typeof(value) = 'object'
                AND value - 'de' - 'en' = '{}'::jsonb
                AND jsonb_typeof(value->'de') = 'string' AND length(btrim(value->>'de')) > 0
                AND jsonb_typeof(value->'en') = 'string' AND length(btrim(value->>'en')) > 0,
                false
            )
        $$
        """
    )


def downgrade() -> None:
    raise NotImplementedError("The stricter label check cannot be downgraded")
