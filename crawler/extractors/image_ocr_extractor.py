"""Image OCR extractor — downloads images and extracts text via Tesseract."""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
from pathlib import Path
from typing import List, Optional
from urllib.parse import urljoin

log = logging.getLogger(__name__)

_OCR_CACHE: dict[str, str] = {}

OCR_TIMEOUT_SECONDS = 15
OCR_MAX_IMAGE_SIZE = (3000, 3000)
_OCR_SEMAPHORE: Optional[asyncio.Semaphore] = None


def _get_semaphore() -> asyncio.Semaphore:
    global _OCR_SEMAPHORE
    if _OCR_SEMAPHORE is None:
        _OCR_SEMAPHORE = asyncio.Semaphore(4)
    return _OCR_SEMAPHORE


async def extract_ocr_blocks(
    rendered_html: str,
    page_url: str,
    base_url: str,
    ocr_cache_dir: Optional[Path] = None,
    timeout: int = OCR_TIMEOUT_SECONDS,
) -> List[dict]:
    """
    Walk rendered HTML, collect meaningful images in DOM order, run OCR,
    and return ordered OCR blocks with metadata.

    Each block:
    {
        "text": str,
        "image_url": str,
        "image_alt": str,
        "section_heading": str,
        "order_index": int,
        "content_source": "image_ocr" | "svg_text",
    }
    """
    from bs4 import BeautifulSoup
    from crawler.extractors.image_detector import is_meaningful_image

    soup = BeautifulSoup(rendered_html, "lxml")
    _remove_decorative_containers(soup)

    ocr_blocks: List[dict] = []
    order_index = 0
    current_heading = ""

    # SVG text extraction — direct DOM text, no OCR needed
    for svg in soup.find_all("svg"):
        svg_text = " ".join(
            t.get_text(strip=True) for t in svg.find_all(["text", "tspan"])
        )
        svg_text = svg_text.strip()
        if svg_text and len(svg_text) > 20:
            ocr_blocks.append({
                "text": svg_text,
                "image_url": "",
                "image_alt": "",
                "section_heading": current_heading,
                "order_index": order_index,
                "content_source": "svg_text",
            })
            order_index += 1

    # Collect candidate images in DOM order
    candidates: List[dict] = []
    for element in soup.find_all(True):
        if element.name in ("h1", "h2", "h3", "h4"):
            current_heading = element.get_text(strip=True)

        if element.name not in ("img", "picture"):
            continue

        src = (
            element.get("src")
            or element.get("data-src")
            or element.get("data-lazy")
            or element.get("data-original")
            or ""
        ).strip()

        if element.name == "picture":
            source = element.find("source")
            if source:
                srcset = source.get("srcset", "").split(",")[0].strip().split()[0]
                src = srcset or src

        if not src or src.startswith("data:"):
            continue

        # Skip SVG files served as <img> — extract via XML text nodes instead
        if src.lower().endswith(".svg"):
            continue

        abs_url = urljoin(page_url, src)
        alt = (element.get("alt") or "").strip()

        try:
            w = int(element.get("width", 0) or 0)
            h = int(element.get("height", 0) or 0)
        except (ValueError, TypeError):
            w, h = 0, 0

        if not is_meaningful_image(element, current_heading, w, h):
            log.debug("Skipping decorative image: %s", abs_url)
            continue

        candidates.append({
            "url": abs_url,
            "alt": alt,
            "section_heading": current_heading,
            "order_index": order_index,
        })
        order_index += 1

    if not candidates:
        return ocr_blocks

    # Fetch and OCR all candidates with bounded concurrency
    semaphore = _get_semaphore()

    async def _fetch_and_ocr(candidate: dict) -> Optional[dict]:
        async with semaphore:
            text = await _ocr_image_url(
                candidate["url"], base_url, ocr_cache_dir, timeout
            )
        if text and len(text.strip()) > 15:
            log.info(
                "OCR extracted %d chars from %s (section: %s)",
                len(text), candidate["url"], candidate["section_heading"],
            )
            return {
                "text": text.strip(),
                "image_url": candidate["url"],
                "image_alt": candidate["alt"],
                "section_heading": candidate["section_heading"],
                "order_index": candidate["order_index"],
                "content_source": "image_ocr",
            }
        log.debug("OCR returned no useful text for: %s", candidate["url"])
        return None

    results = await asyncio.gather(
        *[_fetch_and_ocr(c) for c in candidates], return_exceptions=True
    )
    for res in results:
        if isinstance(res, dict):
            ocr_blocks.append(res)

    # Sort by order_index to maintain DOM order
    ocr_blocks.sort(key=lambda b: b["order_index"])
    return ocr_blocks


async def _ocr_image_url(
    image_url: str,
    base_url: str,
    cache_dir: Optional[Path] = None,
    timeout: int = OCR_TIMEOUT_SECONDS,
) -> str:
    """Download image and run Tesseract OCR. Returns extracted text or empty string."""
    import httpx

    url_hash = hashlib.sha256(image_url.encode()).hexdigest()[:16]

    if url_hash in _OCR_CACHE:
        return _OCR_CACHE[url_hash]

    if cache_dir:
        cache_file = cache_dir / f"{url_hash}.txt"
        if cache_file.exists():
            text = cache_file.read_text(encoding="utf-8")
            _OCR_CACHE[url_hash] = text
            return text

    try:
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=True
        ) as client:
            resp = await client.get(image_url, headers={"Referer": base_url})
            resp.raise_for_status()
            image_bytes = resp.content

        text = await asyncio.get_event_loop().run_in_executor(
            None, _run_tesseract, image_bytes
        )

        _OCR_CACHE[url_hash] = text

        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / f"{url_hash}.txt").write_text(text, encoding="utf-8")

        return text

    except Exception as e:
        log.warning("OCR failed for %s: %s", image_url, e)
        return ""


def _run_tesseract(image_bytes: bytes) -> str:
    """Synchronous Tesseract call — run in executor."""
    try:
        import pytesseract
        from PIL import Image
        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        if image.width > OCR_MAX_IMAGE_SIZE[0] or image.height > OCR_MAX_IMAGE_SIZE[1]:
            image.thumbnail(OCR_MAX_IMAGE_SIZE, Image.LANCZOS)
        text = pytesseract.image_to_string(image, config="--psm 6")
        return text.strip()
    except ImportError:
        log.warning("pytesseract or Pillow not installed — OCR disabled")
        return ""
    except Exception as e:
        log.warning("Tesseract error: %s", e)
        return ""


def _remove_decorative_containers(soup) -> None:
    """Remove nav/footer/icon containers before image scan."""
    for tag in soup.find_all(["nav", "header", "footer"]):
        tag.decompose()


async def structure_ocr_timeline(
    raw_ocr_text: str,
    section_heading: str,
    page_url: str,
    llm_config,
) -> str:
    """Use LLM to convert raw OCR timeline text into structured prose."""
    try:
        from chatbot.rag import llm_client
        prompt = (
            f'The following text was extracted via OCR from a timeline image on a website.\n'
            f'Section: "{section_heading}"\n'
            f'Page: {page_url}\n\n'
            f'Raw OCR text:\n{raw_ocr_text}\n\n'
            f'Rewrite this as a clean, structured list of timeline events. Each event should have:\n'
            f'- Year (if present)\n'
            f'- Title / milestone name\n'
            f'- Brief description\n\n'
            f'Preserve all years and event names exactly as they appear. Do not invent any facts.\n'
            f'If the text is not a timeline, return it cleaned up as plain prose.\n'
            f'Output only the structured text — no preamble.'
        )
        structured = await llm_client.chat(
            messages=[{"role": "user", "content": prompt}],
            config=llm_config,
            temperature=0.0,
            max_tokens=600,
        )
        return structured.strip()
    except Exception:
        return raw_ocr_text
