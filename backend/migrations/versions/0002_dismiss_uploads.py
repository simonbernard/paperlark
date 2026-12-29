"""Failed uploads the user dismissed.

A failed upload stays visible until the user dismisses it; forgotten ones disappear
after a while.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE uploads ADD COLUMN dismissed_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE uploads DROP COLUMN dismissed_at")
