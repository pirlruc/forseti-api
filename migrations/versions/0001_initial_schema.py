"""Initial Forseti schema: guardrails catalog, OIDC reports, auth, and current_deviations view."""

from __future__ import annotations

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create extensions, tables, indexes, and current_deviations view."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute("""
        CREATE TABLE guardrail_versions (
            id BIGSERIAL PRIMARY KEY,
            tag TEXT NOT NULL UNIQUE,
            commit_sha CHAR(40) NOT NULL UNIQUE,
            index_sha256 CHAR(64) NOT NULL UNIQUE,
            imported_at TIMESTAMPTZ NOT NULL,
            is_latest BOOLEAN NOT NULL DEFAULT FALSE
        )
    """)
    op.execute(
        "CREATE UNIQUE INDEX uq_guardrail_versions_latest "
        "ON guardrail_versions (is_latest) WHERE is_latest"
    )

    op.execute("""
        CREATE TABLE packs (
            version_id BIGINT NOT NULL REFERENCES guardrail_versions(id) ON DELETE CASCADE,
            dir TEXT NOT NULL,
            prefix TEXT NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            languages TEXT[] NOT NULL,
            PRIMARY KEY (version_id, dir)
        )
    """)

    op.execute("""
        CREATE TABLE categories (
            version_id BIGINT NOT NULL REFERENCES guardrail_versions(id) ON DELETE CASCADE,
            token TEXT NOT NULL,
            label TEXT NOT NULL,
            PRIMARY KEY (version_id, token)
        )
    """)

    op.execute("""
        CREATE TABLE guardrails (
            id BIGSERIAL PRIMARY KEY,
            version_id BIGINT NOT NULL REFERENCES guardrail_versions(id) ON DELETE CASCADE,
            gid TEXT NOT NULL,
            pack_dir TEXT NOT NULL,
            kind TEXT NOT NULL,
            prefix TEXT NOT NULL,
            category TEXT NOT NULL,
            section TEXT NOT NULL,
            text TEXT NOT NULL,
            rationale TEXT,
            languages TEXT[] NOT NULL,
            deprecated BOOLEAN NOT NULL DEFAULT FALSE,
            source_path TEXT NOT NULL,
            source_line INTEGER NOT NULL,
            search TSVECTOR GENERATED ALWAYS AS (
                setweight(to_tsvector('english', coalesce(gid, '')), 'A') ||
                setweight(to_tsvector('english', coalesce(section, '')), 'B') ||
                setweight(to_tsvector('english', coalesce(text, '')), 'C')
            ) STORED,
            CONSTRAINT uq_guardrails_version_gid UNIQUE (version_id, gid)
        )
    """)
    op.execute("CREATE INDEX ix_guardrails_search ON guardrails USING GIN (search)")
    op.execute("CREATE INDEX ix_guardrails_gid_trgm ON guardrails USING GIN (gid gin_trgm_ops)")
    op.execute("CREATE INDEX ix_guardrails_version_pack ON guardrails (version_id, pack_dir)")
    op.execute("CREATE INDEX ix_guardrails_version_kind ON guardrails (version_id, kind)")
    op.execute("CREATE INDEX ix_guardrails_version_category ON guardrails (version_id, category)")
    op.execute("CREATE INDEX ix_guardrails_languages ON guardrails USING GIN (languages)")

    op.execute("""
        CREATE TABLE thresholds (
            id BIGSERIAL PRIMARY KEY,
            version_id BIGINT NOT NULL REFERENCES guardrail_versions(id) ON DELETE CASCADE,
            pack_dir TEXT NOT NULL,
            key TEXT NOT NULL,
            default_value TEXT NOT NULL,
            gid TEXT,
            CONSTRAINT uq_thresholds_version_pack_key UNIQUE (version_id, pack_dir, key)
        )
    """)

    op.execute("""
        CREATE TABLE repos (
            id BIGSERIAL PRIMARY KEY,
            github_repository_id TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            first_seen TIMESTAMPTZ NOT NULL,
            last_report_at TIMESTAMPTZ
        )
    """)
    op.execute("CREATE INDEX ix_repos_full_name ON repos (full_name)")

    op.execute("""
        CREATE TABLE reports (
            id BIGSERIAL PRIMARY KEY,
            repo_id BIGINT NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            sha CHAR(40) NOT NULL,
            ref TEXT NOT NULL,
            workflow_ref TEXT NOT NULL,
            run_id TEXT NOT NULL,
            run_attempt TEXT NOT NULL,
            guardrails_commit CHAR(40),
            guardrails_version_id BIGINT REFERENCES guardrail_versions(id) ON DELETE SET NULL,
            payload_sha256 CHAR(64) NOT NULL,
            payload JSONB NOT NULL,
            received_at TIMESTAMPTZ NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('accepted', 'pending_version')),
            CONSTRAINT uq_reports_repo_tag_sha UNIQUE (repo_id, tag, sha)
        )
    """)
    op.execute("CREATE INDEX ix_reports_repo_received ON reports (repo_id, received_at DESC, id DESC)")
    op.execute("CREATE INDEX ix_reports_status_commit ON reports (status, guardrails_commit)")

    op.execute("""
        CREATE TABLE deviations (
            id BIGSERIAL PRIMARY KEY,
            report_id BIGINT NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
            gid TEXT NOT NULL,
            key TEXT,
            org_default TEXT,
            repo_value TEXT,
            why TEXT NOT NULL,
            owner TEXT NOT NULL,
            epic TEXT NOT NULL,
            approved_by TEXT,
            review DATE NOT NULL,
            details TEXT,
            findings TEXT[] NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_deviations_report ON deviations (report_id)")
    op.execute("CREATE INDEX ix_deviations_gid ON deviations (gid)")
    op.execute("CREATE INDEX ix_deviations_findings ON deviations USING GIN (findings)")

    op.execute("""
        CREATE TABLE users (
            id UUID PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            disabled_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL
        )
    """)

    op.execute("""
        CREATE TABLE sessions (
            token_hash BYTEA PRIMARY KEY,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf_hash BYTEA NOT NULL,
            expires_at TIMESTAMPTZ NOT NULL,
            last_seen_at TIMESTAMPTZ NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_sessions_user_id ON sessions (user_id)")
    op.execute("CREATE INDEX ix_sessions_expires_at ON sessions (expires_at)")

    op.execute("""
        CREATE TABLE login_attempts (
            id BIGSERIAL PRIMARY KEY,
            username TEXT NOT NULL,
            ip_address TEXT NOT NULL,
            succeeded BOOLEAN NOT NULL,
            attempted_at TIMESTAMPTZ NOT NULL
        )
    """)

    op.execute("""
        CREATE TABLE oidc_jti (
            jti TEXT PRIMARY KEY,
            exp TIMESTAMPTZ NOT NULL
        )
    """)
    op.execute("CREATE INDEX ix_oidc_jti_exp ON oidc_jti (exp)")

    op.execute("""
        CREATE VIEW current_deviations AS
        WITH latest_reports AS (
            SELECT DISTINCT ON (repo_id)
                id AS report_id,
                repo_id,
                tag,
                sha,
                received_at,
                status
            FROM reports
            ORDER BY repo_id, received_at DESC, id DESC
        )
        SELECT
            d.id,
            d.report_id,
            lr.repo_id,
            r.full_name AS repo_full_name,
            lr.tag AS report_tag,
            lr.received_at AS report_received_at,
            lr.status AS report_status,
            d.gid,
            d.key,
            d.org_default,
            d.repo_value,
            d.why,
            d.owner,
            d.epic,
            d.approved_by,
            d.review,
            d.details,
            d.findings
        FROM deviations d
        JOIN latest_reports lr ON lr.report_id = d.report_id
        JOIN repos r ON r.id = lr.repo_id
    """)


def downgrade() -> None:
    """Drop current_deviations view and all Forseti tables in reverse dependency order."""
    op.execute("DROP VIEW IF EXISTS current_deviations")
    op.execute("DROP TABLE IF EXISTS oidc_jti")
    op.execute("DROP TABLE IF EXISTS login_attempts")
    op.execute("DROP TABLE IF EXISTS sessions")
    op.execute("DROP TABLE IF EXISTS users")
    op.execute("DROP TABLE IF EXISTS deviations")
    op.execute("DROP TABLE IF EXISTS reports")
    op.execute("DROP TABLE IF EXISTS repos")
    op.execute("DROP TABLE IF EXISTS thresholds")
    op.execute("DROP TABLE IF EXISTS guardrails")
    op.execute("DROP TABLE IF EXISTS categories")
    op.execute("DROP TABLE IF EXISTS packs")
    op.execute("DROP TABLE IF EXISTS guardrail_versions")
