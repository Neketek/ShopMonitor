"""Enforce SQLite AUTOINCREMENT on items and recipes so deleted IDs are never reused.

Revision ID: 0004_sqlite_autoincrement
Revises: 0003_round2_hardening
Create Date: 2026-12-17 13:35:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_sqlite_autoincrement"
down_revision: str | Sequence[str] | None = "0003_round2_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table(
        "items",
        recreate="always",
        table_kwargs={"sqlite_autoincrement": True},
    ):
        pass
    with op.batch_alter_table(
        "recipes",
        recreate="always",
        table_kwargs={"sqlite_autoincrement": True},
    ):
        pass


def downgrade() -> None:
    with op.batch_alter_table("recipes", recreate="always"):
        pass
    with op.batch_alter_table("items", recreate="always"):
        pass
