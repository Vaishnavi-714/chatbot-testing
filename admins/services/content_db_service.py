"""Content database service using psycopg2 + PGVECTOR_DSN."""

from __future__ import annotations

import json
import logging
import os
from contextlib import contextmanager
from typing import Iterator, Optional

import psycopg2
import psycopg2.pool
from psycopg2.extras import RealDictCursor

LOGGER = logging.getLogger(__name__)

_content_db_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None


def _get_pool() -> psycopg2.pool.ThreadedConnectionPool:
    global _content_db_pool
    if _content_db_pool is None:
        dsn = os.environ.get("PGVECTOR_DSN", "")
        if not dsn:
            raise RuntimeError(
                "PGVECTOR_DSN environment variable is not set. "
                "Configure it in Azure App Service → Configuration → Application Settings."
            )
        _content_db_pool = psycopg2.pool.ThreadedConnectionPool(1, 5, dsn, connect_timeout=10)
        LOGGER.info("ContentDBService connection pool created (min=1, max=5)")
    return _content_db_pool


class ContentDBService:
    """Manages Case Studies, Insights, Pages, Users, and Forms in PostgreSQL."""

    @contextmanager
    def _connection(self) -> Iterator:
        pool = _get_pool()
        conn = pool.getconn()
        try:
            yield conn
        except Exception:
            conn.rollback()
            raise
        finally:
            pool.putconn(conn)

    # ─── Schema initialization ─────────────────────────────────────────────────

    def initialize(self) -> None:
        """Create required tables if they don't exist (idempotent)."""

        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS case_studies (
                        id SERIAL PRIMARY KEY,
                        page VARCHAR(255) UNIQUE NOT NULL,
                        slug VARCHAR(255),
                        version INTEGER NOT NULL DEFAULT 1,
                        tags VARCHAR(500),
                        industry VARCHAR(100),
                        service VARCHAR(100),
                        tag_line VARCHAR(200),
                        meta JSONB NOT NULL,
                        sections JSONB NOT NULL DEFAULT '[]'::jsonb,
                        is_published BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    ALTER TABLE case_studies ADD COLUMN IF NOT EXISTS slug VARCHAR(255);
                """)
                cur.execute("""
                    ALTER TABLE case_studies ADD COLUMN IF NOT EXISTS tags VARCHAR(500);
                """)
                cur.execute("""
                    ALTER TABLE case_studies ADD COLUMN IF NOT EXISTS industry VARCHAR(100);
                """)
                cur.execute("""
                    ALTER TABLE case_studies ADD COLUMN IF NOT EXISTS service VARCHAR(100);
                """)
                cur.execute("""
                    ALTER TABLE case_studies ADD COLUMN IF NOT EXISTS tag_line VARCHAR(200);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_case_studies_page ON case_studies (page);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_case_studies_slug ON case_studies (slug);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_case_studies_published
                    ON case_studies (is_published, created_at DESC);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_case_studies_industry ON case_studies (industry);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_case_studies_service ON case_studies (service);
                """)

                cur.execute("""
                    CREATE TABLE IF NOT EXISTS insights (
                        id SERIAL PRIMARY KEY,
                        page VARCHAR(255) UNIQUE NOT NULL,
                        slug VARCHAR(255),
                        version INTEGER NOT NULL DEFAULT 1,
                        tags VARCHAR(500),
                        industry VARCHAR(100),
                        service VARCHAR(100),
                        meta JSONB NOT NULL,
                        sections JSONB NOT NULL DEFAULT '[]'::jsonb,
                        is_published BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_insights_page ON insights (page);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_insights_slug ON insights (slug);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_insights_published
                    ON insights (is_published, created_at DESC);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_insights_industry ON insights (industry);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_insights_service ON insights (service);
                """)

                cur.execute("""
                    CREATE TABLE IF NOT EXISTS pages (
                        id SERIAL PRIMARY KEY,
                        page VARCHAR(255) UNIQUE NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1,
                        tags VARCHAR(500),
                        meta JSONB NOT NULL DEFAULT '{}'::jsonb,
                        sections JSONB NOT NULL DEFAULT '[]'::jsonb,
                        section_gap_px VARCHAR(50) NOT NULL DEFAULT '40',
                        is_published BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_pages_page ON pages (page);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_pages_published
                    ON pages (is_published, created_at DESC);
                """)

                cur.execute("""
                    CREATE TABLE IF NOT EXISTS users (
                        userid SERIAL PRIMARY KEY,
                        first_name VARCHAR(100) NOT NULL,
                        last_name VARCHAR(100) NOT NULL,
                        emailid VARCHAR(255) UNIQUE NOT NULL,
                        password_hash VARCHAR(255) NOT NULL,
                        contact_number VARCHAR(20),
                        role VARCHAR(50) NOT NULL DEFAULT 'user',
                        isactive BOOLEAN NOT NULL DEFAULT TRUE,
                        created_by INTEGER,
                        updated_by INTEGER,
                        created_on TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_on TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(50) NOT NULL DEFAULT 'user';
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_users_emailid ON users (emailid);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_users_isactive ON users (isactive);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_users_role ON users (role);
                """)

                cur.execute("""
                    CREATE TABLE IF NOT EXISTS forms (
                        id SERIAL PRIMARY KEY,
                        full_name VARCHAR(200) NOT NULL,
                        email_id VARCHAR(255) NOT NULL,
                        phone_number VARCHAR(30),
                        function VARCHAR(200),
                        location VARCHAR(200),
                        region VARCHAR(200),
                        file_path VARCHAR(500),
                        area_of_interest VARCHAR(500),
                        how_can_we_help_you TEXT,
                        is_agreement BOOLEAN NOT NULL DEFAULT FALSE,
                        form_type VARCHAR(50) NOT NULL,
                        is_active BOOLEAN NOT NULL DEFAULT TRUE,
                        created_by INTEGER,
                        created_on TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_by INTEGER,
                        updated_on TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    ALTER TABLE forms ADD COLUMN IF NOT EXISTS region VARCHAR(200);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_forms_form_type ON forms (form_type);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_forms_email_id ON forms (email_id);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_forms_is_active
                    ON forms (is_active, created_on DESC);
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS application_settings (
                        id SERIAL PRIMARY KEY,
                        is_ai_bot_running BOOLEAN NOT NULL DEFAULT TRUE,
                        created_by INTEGER,
                        updated_by INTEGER,
                        created_on TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_on TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        is_active BOOLEAN NOT NULL DEFAULT TRUE
                    );
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_application_settings_active ON application_settings (is_active);
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS accelerators (
                        id SERIAL PRIMARY KEY,
                        page VARCHAR(255) UNIQUE NOT NULL,
                        slug VARCHAR(255),
                        version INTEGER NOT NULL DEFAULT 1,
                        tags VARCHAR(500),
                        industry VARCHAR(100),
                        service VARCHAR(100),
                        meta JSONB NOT NULL,
                        sections JSONB NOT NULL DEFAULT '[]'::jsonb,
                        is_published BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_accelerators_page ON accelerators (page);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_accelerators_slug ON accelerators (slug);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_accelerators_published ON accelerators (is_published, created_at DESC);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_accelerators_industry ON accelerators (industry);
                """)
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS idx_accelerators_service ON accelerators (service);
                """)

                conn.commit()
        LOGGER.info("Content DB tables initialized.")

    # ─── Case Studies CRUD ─────────────────────────────────────────────────────

    def count_case_studies(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
    ) -> int:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM case_studies {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    def list_case_studies(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT *, COUNT(*) OVER() as total_count FROM case_studies {where}
            ORDER BY created_at DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                rows = [dict(r) for r in cur.fetchall()]
                if rows:
                    total_count = rows[0]["total_count"]
                    for r in rows:
                        r.pop("total_count", None)
                else:
                    if offset == 0:
                        total_count = 0
                    else:
                        total_count = self.count_case_studies(published_only, industry, service)
                return rows, total_count

    def get_case_study_by_page(self, page: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM case_studies WHERE page = %s", [page])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_case_study_by_slug(self, slug: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM case_studies WHERE slug = %s", [slug])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_case_study_by_id(self, case_study_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM case_studies WHERE id = %s", [case_study_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def create_case_study(self, data: dict) -> dict:
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO case_studies (
                        page, slug, version, tags, industry, service,
                        tag_line, meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(tag_line)s, %(meta)s, %(sections)s, %(is_published)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def update_case_study(self, page: str, data: dict) -> Optional[dict]:
        data = {k: v for k, v in data.items() if v is not None}
        if not data:
            return self.get_case_study_by_page(page)
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        set_clauses = [f"{key} = %({key})s" for key in data]
        set_clauses.append("updated_at = NOW()")
        data["_page"] = page
        query = f"""
            UPDATE case_studies SET {', '.join(set_clauses)}
            WHERE page = %(_page)s RETURNING *
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, data)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_case_study(self, page: str) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM case_studies WHERE page = %s RETURNING id", [page])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def upsert_case_study(self, data: dict) -> dict:
        defaults = {
            "version": 1,
            "is_published": False,
            "slug": None,
            "tags": None,
            "industry": None,
            "service": None,
            "tag_line": None,
        }
        data = {**defaults, **data}
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO case_studies (
                        page, slug, version, tags, industry, service,
                        tag_line, meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(tag_line)s, %(meta)s, %(sections)s, %(is_published)s
                    )
                    ON CONFLICT (page) DO UPDATE SET
                        slug = EXCLUDED.slug,
                        version = EXCLUDED.version,
                        tags = EXCLUDED.tags,
                        industry = EXCLUDED.industry,
                        service = EXCLUDED.service,
                        tag_line = EXCLUDED.tag_line,
                        meta = EXCLUDED.meta,
                        sections = EXCLUDED.sections,
                        is_published = EXCLUDED.is_published,
                        updated_at = NOW()
                    RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    # ─── Insights CRUD ─────────────────────────────────────────────────────────

    def count_insights(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
    ) -> int:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM insights {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    def list_insights(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT *, COUNT(*) OVER() as total_count FROM insights {where}
            ORDER BY created_at DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                rows = [dict(r) for r in cur.fetchall()]
                if rows:
                    total_count = rows[0]["total_count"]
                    for r in rows:
                        r.pop("total_count", None)
                else:
                    if offset == 0:
                        total_count = 0
                    else:
                        total_count = self.count_insights(published_only, industry, service)
                return rows, total_count

    def get_insight_by_page(self, page: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM insights WHERE page = %s", [page])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_insight_by_slug(self, slug: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM insights WHERE slug = %s", [slug])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_insight_by_id(self, insight_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM insights WHERE id = %s", [insight_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def create_insight(self, data: dict) -> dict:
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO insights (
                        page, slug, version, tags, industry, service,
                        meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(meta)s, %(sections)s, %(is_published)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def update_insight(self, page: str, data: dict) -> Optional[dict]:
        data = {k: v for k, v in data.items() if v is not None}
        if not data:
            return self.get_insight_by_page(page)
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        set_clauses = [f"{key} = %({key})s" for key in data]
        set_clauses.append("updated_at = NOW()")
        data["_page"] = page
        query = f"""
            UPDATE insights SET {', '.join(set_clauses)}
            WHERE page = %(_page)s RETURNING *
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, data)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_insight(self, page: str) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM insights WHERE page = %s RETURNING id", [page])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def upsert_insight(self, data: dict) -> dict:
        defaults = {
            "version": 1,
            "is_published": False,
            "slug": None,
            "tags": None,
            "industry": None,
            "service": None,
        }
        data = {**defaults, **data}
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO insights (
                        page, slug, version, tags, industry, service,
                        meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(meta)s, %(sections)s, %(is_published)s
                    )
                    ON CONFLICT (page) DO UPDATE SET
                        slug = EXCLUDED.slug,
                        version = EXCLUDED.version,
                        tags = EXCLUDED.tags,
                        industry = EXCLUDED.industry,
                        service = EXCLUDED.service,
                        meta = EXCLUDED.meta,
                        sections = EXCLUDED.sections,
                        is_published = EXCLUDED.is_published,
                        updated_at = NOW()
                    RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    # ─── Pages CRUD ────────────────────────────────────────────────────────────

    def count_pages(self, published_only: bool = True) -> int:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM pages {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    def list_pages(
        self,
        published_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT * FROM pages {where}
            ORDER BY created_at DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(r) for r in cur.fetchall()]

    def get_page_by_id(self, page_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM pages WHERE id = %s", [page_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_page_by_page(self, page: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM pages WHERE page = %s", [page])
                row = cur.fetchone()
                return dict(row) if row else None

    def create_page(self, data: dict) -> dict:
        data.setdefault("sections", [])
        data.setdefault("section_gap_px", "40")
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO pages (
                        page, version, tags, meta, sections, section_gap_px, is_published
                    ) VALUES (
                        %(page)s, %(version)s, %(tags)s, %(meta)s,
                        %(sections)s, %(section_gap_px)s, %(is_published)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def update_page(self, page: str, data: dict) -> Optional[dict]:
        data = {k: v for k, v in data.items() if v is not None}
        if not data:
            return self.get_page_by_page(page)
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        set_clauses = [f"{key} = %({key})s" for key in data]
        set_clauses.append("updated_at = NOW()")
        data["_page"] = page
        query = f"""
            UPDATE pages SET {', '.join(set_clauses)}
            WHERE page = %(_page)s RETURNING *
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, data)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_page(self, page: str) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM pages WHERE page = %s RETURNING id", [page])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    # ─── Users CRUD ────────────────────────────────────────────────────────────

    def create_user(self, data: dict) -> dict:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO users (
                        first_name, last_name, emailid, password_hash,
                        contact_number, role, isactive, created_by
                    ) VALUES (
                        %(first_name)s, %(last_name)s, %(emailid)s, %(password_hash)s,
                        %(contact_number)s, %(role)s, %(isactive)s, %(created_by)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def get_user_by_id(self, userid: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM users WHERE userid = %s", [userid])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_user_by_email(self, emailid: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM users WHERE emailid = %s", [emailid])
                row = cur.fetchone()
                return dict(row) if row else None

    def list_users(
        self,
        active_only: bool = True,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        conditions = []
        params: list = []
        if active_only:
            conditions.append("isactive = TRUE")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT * FROM users {where}
            ORDER BY created_on DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(r) for r in cur.fetchall()]

    def update_user(self, userid: int, data: dict) -> Optional[dict]:
        set_parts = []
        params = []
        for key, value in data.items():
            if key != "userid":
                set_parts.append(f"{key} = %s")
                params.append(value)
        if not set_parts:
            return self.get_user_by_id(userid)
        set_parts.append("updated_on = NOW()")
        params.append(userid)
        query = f"UPDATE users SET {', '.join(set_parts)} WHERE userid = %s RETURNING *"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_user(self, userid: int) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM users WHERE userid = %s RETURNING userid", [userid])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def count_users(self, active_only: bool = True) -> int:
        conditions = []
        params: list = []
        if active_only:
            conditions.append("isactive = TRUE")
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM users {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    # ─── Forms CRUD ────────────────────────────────────────────────────────────

    _FORM_FIELDS = (
        "full_name",
        "email_id",
        "phone_number",
        "function",
        "location",
        "region",
        "file_path",
        "area_of_interest",
        "how_can_we_help_you",
        "is_agreement",
        "form_type",
        "is_active",
        "created_by",
    )

    def create_form(self, data: dict) -> dict:
        payload = {f: data.get(f) for f in self._FORM_FIELDS}
        payload.setdefault("is_agreement", False)
        payload.setdefault("is_active", True)
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO forms (
                        full_name, email_id, phone_number, function, location,
                        region, file_path, area_of_interest, how_can_we_help_you,
                        is_agreement, form_type, is_active, created_by
                    ) VALUES (
                        %(full_name)s, %(email_id)s, %(phone_number)s, %(function)s, %(location)s,
                        %(region)s, %(file_path)s, %(area_of_interest)s, %(how_can_we_help_you)s,
                        %(is_agreement)s, %(form_type)s, %(is_active)s, %(created_by)s
                    ) RETURNING *
                    """,
                    payload,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def get_form_by_id(self, form_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM forms WHERE id = %s", [form_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def list_forms(
        self,
        active_only: bool = False,
        form_type: Optional[str] = None,
        region: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        conditions: list[str] = []
        params: list = []
        if active_only:
            conditions.append("is_active = TRUE")
        if form_type:
            conditions.append("form_type = %s")
            params.append(form_type)
        if region:
            conditions.append("region = %s")
            params.append(region)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT * FROM forms {where}
            ORDER BY created_on DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(r) for r in cur.fetchall()]

    def count_forms(
        self,
        active_only: bool = False,
        form_type: Optional[str] = None,
        region: Optional[str] = None,
    ) -> int:
        conditions: list[str] = []
        params: list = []
        if active_only:
            conditions.append("is_active = TRUE")
        if form_type:
            conditions.append("form_type = %s")
            params.append(form_type)
        if region:
            conditions.append("region = %s")
            params.append(region)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM forms {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    def update_form(self, form_id: int, data: dict) -> Optional[dict]:
        allowed = set(self._FORM_FIELDS) | {"updated_by"}
        clean = {k: v for k, v in data.items() if k in allowed and v is not None}
        if not clean:
            return self.get_form_by_id(form_id)
        set_parts = [f"{k} = %s" for k in clean]
        set_parts.append("updated_on = NOW()")
        params = list(clean.values())
        params.append(form_id)
        query = f"UPDATE forms SET {', '.join(set_parts)} WHERE id = %s RETURNING *"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_form(self, form_id: int) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM forms WHERE id = %s RETURNING id", [form_id])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def create_application_setting(self, data: dict) -> dict:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO application_settings (
                        is_ai_bot_running, created_by, is_active
                    ) VALUES (
                        %(is_ai_bot_running)s, %(created_by)s, %(is_active)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def get_application_setting_by_id(self, setting_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM application_settings WHERE id = %s", [setting_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def list_application_settings(self, limit: int = 100, offset: int = 0) -> tuple[list[dict], int]:
        query = """
            SELECT *, COUNT(*) OVER() as total_count FROM application_settings
            ORDER BY created_on DESC LIMIT %s OFFSET %s
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, [limit, offset])
                rows = [dict(r) for r in cur.fetchall()]
                if rows:
                    total_count = rows[0]["total_count"]
                    for r in rows:
                        r.pop("total_count", None)
                else:
                    if offset == 0:
                        total_count = 0
                    else:
                        cur.execute("SELECT COUNT(*) as count FROM application_settings")
                        res = cur.fetchone()
                        total_count = res["count"] if res else 0
                return rows, total_count

    def update_application_setting(self, setting_id: int, data: dict) -> Optional[dict]:
        data = {k: v for k, v in data.items() if v is not None}
        if not data:
            return self.get_application_setting_by_id(setting_id)
        set_clauses = [f"{key} = %({key})s" for key in data]
        set_clauses.append("updated_on = NOW()")
        data["_id"] = setting_id
        query = f"""
            UPDATE application_settings SET {', '.join(set_clauses)}
            WHERE id = %(_id)s RETURNING *
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, data)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_application_setting(self, setting_id: int) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM application_settings WHERE id = %s RETURNING id", [setting_id])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def count_accelerators(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
    ) -> int:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT COUNT(*) as count FROM accelerators {where}"
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                result = cur.fetchone()
                return result["count"] if result else 0

    def list_accelerators(
        self,
        published_only: bool = True,
        industry: Optional[str] = None,
        service: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        conditions = []
        params: list = []
        if published_only:
            conditions.append("is_published = TRUE")
        if industry:
            conditions.append("industry = %s")
            params.append(industry)
        if service:
            conditions.append("service = %s")
            params.append(service)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT *, COUNT(*) OVER() as total_count FROM accelerators {where}
            ORDER BY created_at DESC LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                rows = [dict(r) for r in cur.fetchall()]
                if rows:
                    total_count = rows[0]["total_count"]
                    for r in rows:
                        r.pop("total_count", None)
                else:
                    if offset == 0:
                        total_count = 0
                    else:
                        total_count = self.count_accelerators(published_only, industry, service)
                return rows, total_count

    def get_accelerator_by_page(self, page: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM accelerators WHERE page = %s", [page])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_accelerator_by_slug(self, slug: str) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM accelerators WHERE slug = %s", [slug])
                row = cur.fetchone()
                return dict(row) if row else None

    def get_accelerator_by_id(self, accelerator_id: int) -> Optional[dict]:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM accelerators WHERE id = %s", [accelerator_id])
                row = cur.fetchone()
                return dict(row) if row else None

    def create_accelerator(self, data: dict) -> dict:
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO accelerators (
                        page, slug, version, tags, industry, service,
                        meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(meta)s, %(sections)s, %(is_published)s
                    ) RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)

    def update_accelerator(self, page: str, data: dict) -> Optional[dict]:
        data = {k: v for k, v in data.items() if v is not None}
        if not data:
            return self.get_accelerator_by_page(page)
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        set_clauses = [f"{key} = %({key})s" for key in data]
        set_clauses.append("updated_at = NOW()")
        data["_page"] = page
        query = f"""
            UPDATE accelerators SET {', '.join(set_clauses)}
            WHERE page = %(_page)s RETURNING *
        """
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, data)
                result = cur.fetchone()
                conn.commit()
                return dict(result) if result else None

    def delete_accelerator(self, page: str) -> bool:
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("DELETE FROM accelerators WHERE page = %s RETURNING id", [page])
                result = cur.fetchone()
                conn.commit()
                return result is not None

    def upsert_accelerator(self, data: dict) -> dict:
        defaults = {
            "version": 1,
            "is_published": False,
            "slug": None,
            "tags": None,
            "industry": None,
            "service": None,
        }
        data = {**defaults, **data}
        if "meta" in data and not isinstance(data["meta"], str):
            data["meta"] = json.dumps(data["meta"])
        if "sections" in data and not isinstance(data["sections"], str):
            data["sections"] = json.dumps(data["sections"])
        with self._connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    INSERT INTO accelerators (
                        page, slug, version, tags, industry, service,
                        meta, sections, is_published
                    ) VALUES (
                        %(page)s, %(slug)s, %(version)s, %(tags)s, %(industry)s, %(service)s,
                        %(meta)s, %(sections)s, %(is_published)s
                    )
                    ON CONFLICT (page) DO UPDATE SET
                        slug = EXCLUDED.slug,
                        version = EXCLUDED.version,
                        tags = EXCLUDED.tags,
                        industry = EXCLUDED.industry,
                        service = EXCLUDED.service,
                        meta = EXCLUDED.meta,
                        sections = EXCLUDED.sections,
                        is_published = EXCLUDED.is_published,
                        updated_at = NOW()
                    RETURNING *
                    """,
                    data,
                )
                result = cur.fetchone()
                conn.commit()
                return dict(result)


def get_content_db_service() -> ContentDBService:
    return ContentDBService()
