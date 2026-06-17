"""Unit tests for crawler/config.py skip_paths, load_more_selector, and the
env-var overrides that let Azure App Service tune timeouts/pagination
independently of localhost without touching settings.yaml."""

from crawler.config import CrawlerConfig, load_config
from crawler.extractors.link_extractor import matches_skip_pattern


def test_case_studies_old_path_in_skip_paths():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    assert "/case-studies" in cfg.skip_paths


def test_case_studies_filter_url_is_skipped():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    result = matches_skip_pattern(
        "https://technossus.com/case-studies?industry=healthcare",
        cfg.skip_paths, cfg.skip_extensions, cfg.skip_path_patterns,
    )
    assert result is True, "/case-studies?... must be skipped"


def test_case_studies_bare_path_is_skipped():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    result = matches_skip_pattern(
        "https://technossus.com/case-studies",
        cfg.skip_paths, cfg.skip_extensions, cfg.skip_path_patterns,
    )
    assert result is True, "/case-studies must be skipped"


def test_resources_case_studies_not_skipped():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    result = matches_skip_pattern(
        "https://technossus.com/resources/case-studies",
        cfg.skip_paths, cfg.skip_extensions, cfg.skip_path_patterns,
    )
    assert result is False, "/resources/case-studies must NOT be skipped"


def test_resources_case_studies_article_not_skipped():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    result = matches_skip_pattern(
        "https://technossus.com/resources/case-studies/my-article",
        cfg.skip_paths, cfg.skip_extensions, cfg.skip_path_patterns,
    )
    assert result is False, "/resources/case-studies/<slug> must NOT be skipped"


# ── pagination defaults (CrawlerConfig dataclass) ───────────────────────

def test_pagination_defaults_unchanged_from_prior_hardcoded_values():
    cfg = CrawlerConfig(base_url="https://technossus.com")
    assert cfg.pagination_max_pages == 20
    assert cfg.pagination_max_transient_errors == 5


# ── load_config() env var overrides ─────────────────────────────────────
# These let an Azure App Service deployment raise timeouts/pagination
# tolerance via App Settings without touching settings.yaml or affecting
# localhost (where the env vars are unset and the YAML/dataclass defaults
# apply unchanged).

def _write_minimal_settings_yaml(tmp_path) -> str:
    path = tmp_path / "settings.yaml"
    path.write_text(
        "crawler:\n"
        "  base_url: \"\"\n"
        "  request_timeout: 15\n"
        "  nav_timeout: 30\n"
        "  pagination_max_pages: 20\n"
        "  pagination_max_transient_errors: 5\n"
    )
    return str(path)


def test_load_config_uses_yaml_defaults_when_no_env_override(tmp_path, monkeypatch):
    monkeypatch.delenv("CRAWLER_REQUEST_TIMEOUT", raising=False)
    monkeypatch.delenv("CRAWLER_NAV_TIMEOUT", raising=False)
    monkeypatch.delenv("CRAWLER_PAGINATION_MAX_PAGES", raising=False)
    monkeypatch.delenv("CRAWLER_PAGINATION_MAX_TRANSIENT_ERRORS", raising=False)

    cfg = load_config(
        config_path=_write_minimal_settings_yaml(tmp_path),
        base_url="https://technossus.com",
    )

    assert cfg.request_timeout == 15
    assert cfg.nav_timeout == 30
    assert cfg.pagination_max_pages == 20
    assert cfg.pagination_max_transient_errors == 5


def test_load_config_env_vars_override_yaml(tmp_path, monkeypatch):
    """Simulates Azure App Settings raising these independently of the
    localhost-tuned settings.yaml values."""
    monkeypatch.setenv("CRAWLER_REQUEST_TIMEOUT", "45")
    monkeypatch.setenv("CRAWLER_NAV_TIMEOUT", "60")
    monkeypatch.setenv("CRAWLER_PAGINATION_MAX_PAGES", "30")
    monkeypatch.setenv("CRAWLER_PAGINATION_MAX_TRANSIENT_ERRORS", "8")

    cfg = load_config(
        config_path=_write_minimal_settings_yaml(tmp_path),
        base_url="https://technossus.com",
    )

    assert cfg.request_timeout == 45
    assert cfg.nav_timeout == 60
    assert cfg.pagination_max_pages == 30
    assert cfg.pagination_max_transient_errors == 8
