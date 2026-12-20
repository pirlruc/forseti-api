"""Wave 2 schema refinements: multi-guardrail thresholds and VARCHAR commit SHAs."""

from __future__ import annotations

from alembic import op

revision = "0002_wave2_schema"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Allow shared threshold keys across guardrails and remove CHAR(40) right-padding."""
    op.execute("ALTER TABLE thresholds DROP CONSTRAINT uq_thresholds_version_pack_key")
    op.execute(
        "ALTER TABLE thresholds ADD CONSTRAINT uq_thresholds_version_pack_key_gid "
        "UNIQUE NULLS NOT DISTINCT (version_id, pack_dir, key, gid)"
    )
    op.execute(
        "ALTER TABLE guardrail_versions "
        "ALTER COLUMN commit_sha TYPE VARCHAR(40) USING RTRIM(commit_sha)"
    )
    op.execute(
        "ALTER TABLE reports "
        "ALTER COLUMN guardrails_commit TYPE VARCHAR(40) USING RTRIM(guardrails_commit)"
    )


def downgrade() -> None:
    """Restore original threshold unique constraint and CHAR(40) columns.

    The old constraint allows one row per (version, pack, key). Where guardrails share
    a key, only the first imported row is kept. The other rows are lost: importing the
    same index again does not restore them, so take a backup first.
    """
    op.execute("ALTER TABLE reports ALTER COLUMN guardrails_commit TYPE CHAR(40)")
    op.execute("ALTER TABLE guardrail_versions ALTER COLUMN commit_sha TYPE CHAR(40)")
    op.execute("ALTER TABLE thresholds DROP CONSTRAINT uq_thresholds_version_pack_key_gid")
    op.execute(
        "DELETE FROM thresholds t USING thresholds k "
        "WHERE t.version_id = k.version_id AND t.pack_dir = k.pack_dir "
        "AND t.key = k.key AND t.id > k.id"
    )
    op.execute(
        "ALTER TABLE thresholds ADD CONSTRAINT uq_thresholds_version_pack_key "
        "UNIQUE (version_id, pack_dir, key)"
    )
