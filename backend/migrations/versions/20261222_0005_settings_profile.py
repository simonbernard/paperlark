from alembic import op

revision = "20261222_0005"
down_revision = "20261222_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Free text about the owner of the filing structure, e.g. a company and its role.
    op.execute(
        "ALTER TABLE settings ADD COLUMN profile text NOT NULL DEFAULT '' "
        "CHECK (length(profile) <= 4000)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE settings DROP COLUMN profile")
