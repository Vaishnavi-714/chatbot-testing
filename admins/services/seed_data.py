"""Seed data for Case Studies and Insights."""

from __future__ import annotations

import logging

from admins.services.content_db_service import ContentDBService

LOGGER = logging.getLogger(__name__)


# ─── Case Study seed data ──────────────────────────────────────────────────────

CASE_STUDIES_SEED: list[dict] = [
    {
        "page": "case-study-healthcare-mobile-platform",
        "slug": "healthcare-mobile-platform",
        "version": 1,
        "tags": "HEALTHCARE • MOBILE PLATFORM",
        "industry": "Healthcare",
        "service": "Product Engineering",
        "tag_line": "HEALTHCARE • MOBILE PLATFORM",
        "meta": {
            "title": "Mobile Platform Increases Company Value for Healthcare Benefits Provider — Technossus",
            "description": "A leading healthcare benefits provider needed a mobile strategy to extend services to brokers, employers, and end users, with seamless data integration across insurers, brokers, and enterprise systems.",
            "canonicalPath": "/case-studies/healthcare-mobile-platform",
            "ogImageUrl": "/assets/fbbad1d37f7a4e076de4d16631dc6863c6c4444a.optimized.webp",
        },
        "sections": [
            {
                "template": "CASE_STUDY_HERO_SECTION",
                "id": "healthcare-hero",
                "tagLine": "HEALTHCARE • MOBILE PLATFORM",
                "title": "Mobile Platform Increases Company Value for Healthcare Benefits Provider",
                "heroImageUrl": "/assets/fbbad1d37f7a4e076de4d16631dc6863c6c4444a.optimized.webp",
            },
            {
                "template": "CLIENT_CHALLENGE_SECTION",
                "id": "healthcare-challenge",
                "left": {
                    "clientName": "Healthcare Benefits Provider",
                    "clientDescription": "A leading healthcare benefits provider needed a mobile strategy to extend services to brokers, employers, and end users, with seamless data integration across insurers, brokers, and enterprise systems.",
                },
                "right": {
                    "heading": "Disconnected systems limiting mobile reach",
                    "body": "The client lacked a unified mobile presence to serve brokers, employers, and end users.",
                },
            },
            {
                "template": "SOLUTION_SECTION",
                "id": "healthcare-solution",
                "heading": "Scalable mobile platform with deep enterprise integration",
                "left": {"body": "Technossus designed and delivered a scalable mobile platform."},
                "right": {
                    "capabilities": [
                        "Cross-platform mobile application for iOS and Android",
                        "Real-time data integration with insurer and broker systems",
                        "Role-based experiences for brokers, employers, and members",
                        "Secure authentication and HIPAA-compliant data handling",
                    ]
                },
            },
            {
                "template": "IMPACT_SECTION",
                "id": "healthcare-impact",
                "heading": "Greater reach. Higher value. Faster growth.",
                "description": "The mobile platform expanded the client's market reach.",
                "impactCards": [
                    {"title": "Expanded Market Reach", "body": "The mobile platform enabled the client to extend services."},
                    {"title": "Increased Company Valuation", "body": "Directly contributing to increased company value."},
                ],
                "industryStats": [
                    {"value": "90%", "label": "Of healthcare consumers prefer mobile access"},
                    {"value": "3x", "label": "Faster benefits enrollment via mobile vs. desktop"},
                ],
            },
        ],
        "is_published": True,
    }
]


def seed_case_studies(svc: ContentDBService) -> dict:
    """Seed case studies from inline dataset. Idempotent."""
    seeded_count = 0
    failed_count = 0
    for case_study_data in CASE_STUDIES_SEED:
        try:
            svc.upsert_case_study(case_study_data)
            seeded_count += 1
        except Exception as e:
            failed_count += 1
            LOGGER.error(f"Failed to seed case study {case_study_data['page']}: {e}", exc_info=True)
    total = len(CASE_STUDIES_SEED)
    LOGGER.info(f"Case studies seeding complete: {seeded_count}/{total}")
    return {"seeded": seeded_count, "total": total, "failed": failed_count}


# ─── Insights seed ─────────────────────────────────────────────────────────────


def seed_insights(svc: ContentDBService) -> dict:
    """Seed insights from Insights JSON.json at project root. Idempotent."""
    import json
    from pathlib import Path

    # admins/services/seed_data.py -> admins/services -> admins -> project root
    json_file = Path(__file__).parent.parent.parent / "Insights JSON.json"

    if not json_file.exists():
        LOGGER.error(f"Insights JSON file not found at {json_file}")
        return {"seeded": 0, "total": 0, "failed": 0, "error": "File not found"}

    try:
        with open(json_file, "r", encoding="utf-8") as f:
            insights_data = json.load(f)
    except json.JSONDecodeError as e:
        LOGGER.error(f"Failed to parse Insights JSON: {e}")
        return {"seeded": 0, "total": 0, "failed": 0, "error": "Invalid JSON"}
    except Exception as e:
        LOGGER.error(f"Failed to read Insights JSON: {e}", exc_info=True)
        return {"seeded": 0, "total": 0, "failed": 0, "error": str(e)}

    if not isinstance(insights_data, list):
        insights_data = [insights_data] if insights_data else []

    total_count = len(insights_data)
    seeded_count = 0
    failed_count = 0

    for insight_data in insights_data:
        try:
            if "page" not in insight_data or "meta" not in insight_data or "sections" not in insight_data:
                LOGGER.warning(f"Skipping insight with missing required fields: {insight_data.get('page', 'unknown')}")
                failed_count += 1
                continue
            insight_data.setdefault("version", 1)
            insight_data.setdefault("is_published", True)
            insight_data.setdefault("slug", None)
            insight_data.setdefault("tags", None)
            insight_data.setdefault("industry", None)
            insight_data.setdefault("service", None)
            svc.upsert_insight(insight_data)
            seeded_count += 1
        except Exception as e:
            failed_count += 1
            LOGGER.error(f"Failed to seed insight {insight_data.get('page', 'unknown')}: {e}", exc_info=True)

    LOGGER.info(f"Insights seeding complete: {seeded_count}/{total_count}")
    return {"seeded": seeded_count, "total": total_count, "failed": failed_count}
