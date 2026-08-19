"""Add missing notifications.sent_at column.

Модель `Notification` (database/models/notification.py) объявила
``sent_at = Column(DateTime, default=datetime.utcnow, nullable=False)``,
но в первой миграции колонку забыли создать. SELECT из notification_repository
включает ``notifications.sent_at`` — на пустой БД любой первый
``check_exists()`` падает с UndefinedColumnError, отравляет async-транзакцию,
и весь батч событий уходит в /dev/null без отправки в Telegram.

Бэкап-планом было бы удалить ``sent_at`` из модели, но колонка реально нужна
дедупу нотификаций (TTL у NOTIFICATION_DEDUP_TTL = 12h), так что заполняем её
существующим created_at, чтобы старые записи не считались "никогда не
отправленными".

Revision ID: 003_notifications_sent_at
Revises: 002_per_user_task_prices
"""
from alembic import op
import sqlalchemy as sa


revision = "003_notifications_sent_at"
down_revision = "002_per_user_task_prices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {c["name"] for c in inspector.get_columns("notifications")}

    if "sent_at" in columns:
        # Идемпотентность: если кто-то уже руками докинул колонку, ничего не делаем.
        return

    # 1) Добавляем nullable, чтобы upgrade не падал на существующих строках.
    op.add_column(
        "notifications",
        sa.Column("sent_at", sa.DateTime(), nullable=True),
    )
    # 2) Бэкфилим существующие записи временем создания (лучшее, что у нас есть).
    op.execute("UPDATE notifications SET sent_at = created_at WHERE sent_at IS NULL")
    # 3) Поднимаем NOT NULL — модель этого ждёт.
    op.alter_column("notifications", "sent_at", nullable=False)


def downgrade() -> None:
    op.drop_column("notifications", "sent_at")
