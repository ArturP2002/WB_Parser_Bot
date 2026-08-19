"""Add bootstrap_done flag to search_tasks."""
from alembic import op
import sqlalchemy as sa


revision = "004_bootstrap_done"
down_revision = "003_notifications_sent_at"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("search_tasks")}

    if "bootstrap_done" in columns:
        return

    op.add_column(
        "search_tasks",
        sa.Column("bootstrap_done", sa.Boolean(), nullable=False, server_default="false"),
    )
    # Tasks that were already monitored skip the initial spam pass.
    op.execute(
        "UPDATE search_tasks SET bootstrap_done = true WHERE last_check IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_column("search_tasks", "bootstrap_done")
