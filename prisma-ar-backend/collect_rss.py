"""Recolección RSS persistente e idempotente para Prisma AR.

No descarga el cuerpo completo de las notas ni utiliza IA.
Ejecutar desde prisma-ar-backend:
    python collect_rss.py
"""
from __future__ import annotations

import argparse
import hashlib
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import requests
from bs4 import BeautifulSoup

from core.supabase_client import obtener_cliente_supabase


USER_AGENT = "PrismaAR/0.1 (+https://github.com/ArielG6/prisma-noticias-ar)"
TIMEOUT_SECONDS = 25
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
DEFAULT_LIMIT_PER_FEED = 100
TRACKING_PREFIXES = ("utm_",)
TRACKING_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "referrer"}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean_text(value: Any) -> str:
    if not value:
        return ""
    if isinstance(value, list):
        value = " ".join(str(item.get("value", "")) for item in value)
    return BeautifulSoup(str(value), "html.parser").get_text(" ", strip=True).strip()


def normalize_url(url: str) -> str:
    """Elimina fragmentos y parámetros de tracking sin alterar parámetros funcionales."""
    parts = urlsplit(url.strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_KEYS
        and not any(key.lower().startswith(prefix) for prefix in TRACKING_PREFIXES)
    ]
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query, doseq=True), "")
    )


def parse_entry_date(entry: Any) -> str | None:
    for key in ("published", "updated", "created"):
        raw = entry.get(key)
        if not raw:
            continue
        try:
            value = parsedate_to_datetime(raw)
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError, OverflowError):
            pass
    for key in ("published_parsed", "updated_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError):
                pass
    return None


def download_feed(url: str) -> tuple[int | None, bytes | None, str | None]:
    try:
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT_SECONDS,
            stream=True,
            allow_redirects=True,
        ) as response:
            status = response.status_code
            if status != 200:
                return status, None, f"HTTP {status}"
            chunks: list[bytes] = []
            size = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES:
                    return status, None, "La respuesta supera el límite de 5 MB."
                chunks.append(chunk)
            return status, b"".join(chunks), None
    except requests.RequestException as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def canonical_from_entry(entry: Any, source_url: str) -> str:
    for item in entry.get("links", []) or []:
        if item.get("rel") == "canonical" and item.get("href"):
            return normalize_url(item["href"])
    return normalize_url(source_url)


def content_digest(title: str, summary: str, author: str) -> str:
    payload = "\n".join((title, summary, author))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_existing_article(
    supabase: Any, media_outlet_id: str, canonical_url: str
) -> dict[str, Any] | None:
    sources = (
        supabase.table("article_sources")
        .select("article_id")
        .eq("canonical_url", canonical_url)
        .limit(20)
        .execute()
    )
    for source in sources.data or []:
        article = (
            supabase.table("articles")
            .select("id, media_outlet_id, category_id, first_published_at")
            .eq("id", source["article_id"])
            .limit(1)
            .execute()
        )
        if article.data and article.data[0]["media_outlet_id"] == media_outlet_id:
            return article.data[0]
    return None


def persist_entry(
    supabase: Any, feed: dict[str, Any], entry: Any
) -> tuple[bool, bool]:
    source_url = str(entry.get("link") or "").strip()
    title = clean_text(entry.get("title"))
    if not source_url or not title:
        return False, False

    canonical_url = canonical_from_entry(entry, source_url)
    summary = clean_text(entry.get("summary") or entry.get("description"))
    if not summary and entry.get("content"):
        summary = clean_text(entry["content"][0].get("value", ""))
    summary = summary[:5000]
    author = clean_text(entry.get("author"))
    published_at = parse_entry_date(entry)
    digest = content_digest(title, summary, author)

    article = find_existing_article(
        supabase, feed["media_outlet_id"], canonical_url
    )
    created = article is None

    if created:
        payload = {
            "media_outlet_id": feed["media_outlet_id"],
            "category_id": feed.get("category_id"),
            "first_published_at": published_at,
            "last_seen_at": utc_now(),
            "access_level": "title_and_summary" if summary else "unknown",
            "language_code": "es",
            "status": "active",
        }
        inserted = supabase.table("articles").insert(payload).execute()
        if not inserted.data:
            raise RuntimeError("Supabase no devolvió el artículo recién creado.")
        article_id = inserted.data[0]["id"]
        version_no = 1
        changed = True
    else:
        article_id = article["id"]
        latest = (
            supabase.table("article_versions")
            .select("version_no, content_hash")
            .eq("article_id", article_id)
            .order("version_no", desc=True)
            .limit(1)
            .execute()
        )
        if latest.data:
            version_no = int(latest.data[0]["version_no"])
            changed = latest.data[0].get("content_hash") != digest
            if changed:
                version_no += 1
        else:
            version_no = 1
            changed = True

        updates: dict[str, Any] = {"last_seen_at": utc_now()}
        if article.get("category_id") is None and feed.get("category_id") is not None:
            updates["category_id"] = feed["category_id"]
        if article.get("first_published_at") is None and published_at:
            updates["first_published_at"] = published_at
        supabase.table("articles").update(updates).eq("id", article_id).execute()

    # Registrar la URL original de cada feed/entrada, sin duplicar la misma URL
    # dentro del mismo artículo.
    existing_source = (
        supabase.table("article_sources")
        .select("id")
        .eq("article_id", article_id)
        .eq("source_url", source_url)
        .limit(1)
        .execute()
    )
    if not existing_source.data:
        supabase.table("article_sources").insert(
            {
                "article_id": article_id,
                "source_url": source_url,
                "canonical_url": canonical_url,
                "source_type": "rss_item",
                "is_current": True,
            }
        ).execute()
    else:
        supabase.table("article_sources").update(
            {"canonical_url": canonical_url, "is_current": True, "last_seen_at": utc_now()}
        ).eq("id", existing_source.data[0]["id"]).execute()

    if changed:
        supabase.table("article_versions").insert(
            {
                "article_id": article_id,
                "version_no": version_no,
                "title": title,
                "summary": summary or None,
                "author_name": author or None,
                "published_at": published_at,
                "content_hash": digest,
                "extraction_method": "rss",
                "raw_metadata": {
                    "feed_name": feed["feed_name"],
                    "feed_url": feed["feed_url"],
                    "source_feed_id": feed["id"],
                    "guid": str(entry.get("id") or "")[:1000],
                },
            }
        ).execute()

    return created, changed


def process_feed(
    supabase: Any, feed: dict[str, Any], collection_run_id: str, limit: int
) -> tuple[int, int, int, str | None]:
    fetch_row = supabase.table("source_fetches").insert(
        {
            "collection_run_id": collection_run_id,
            "media_outlet_id": feed["media_outlet_id"],
            "source_feed_id": feed["id"],
            "feed_url": feed["feed_url"],
            "status": "running",
            "started_at": utc_now(),
        }
    ).execute()
    fetch_id = fetch_row.data[0]["id"]

    status, body, error = download_feed(feed["feed_url"])
    if error:
        fetch_status = "rate_limited" if status == 429 else "failed"
        supabase.table("source_fetches").update(
            {
                "completed_at": utc_now(),
                "http_status": status,
                "status": fetch_status,
                "error_detail": error[:2000],
            }
        ).eq("id", fetch_id).execute()
        return 0, 0, 1, error

    parsed = feedparser.parse(body)
    if not parsed.version:
        error = "Respuesta HTTP correcta, pero formato RSS/Atom no reconocido."
        supabase.table("source_fetches").update(
            {
                "completed_at": utc_now(),
                "http_status": status,
                "status": "invalid_feed",
                "error_detail": error,
            }
        ).eq("id", fetch_id).execute()
        return 0, 0, 1, error

    entries = parsed.entries[:limit]
    discovered = len(entries)
    created_count = 0
    try:
        for entry in entries:
            created, _changed = persist_entry(supabase, feed, entry)
            if created:
                created_count += 1
        supabase.table("source_fetches").update(
            {
                "completed_at": utc_now(),
                "http_status": status,
                "status": "succeeded",
                "items_found": discovered,
                "error_detail": None,
            }
        ).eq("id", fetch_id).execute()
        return discovered, created_count, 0, None
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        supabase.table("source_fetches").update(
            {
                "completed_at": utc_now(),
                "http_status": status,
                "status": "failed",
                "items_found": discovered,
                "error_detail": error[:2000],
            }
        ).eq("id", fetch_id).execute()
        return discovered, created_count, 1, error


def main() -> None:
    parser = argparse.ArgumentParser(description="Recolecta feeds RSS activos de Prisma AR.")
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT_PER_FEED)
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Descarga y cuenta entradas sin escribir nada en Supabase.",
    )
    args = parser.parse_args()
    if args.limit < 1 or args.limit > 500:
        parser.error("--limit debe estar entre 1 y 500.")

    supabase = obtener_cliente_supabase()
    feeds_response = (
        supabase.table("source_feeds")
        .select("id, media_outlet_id, category_id, feed_name, feed_url")
        .eq("is_active", True)
        .eq("verification_status", "verified")
        .order("feed_name")
        .execute()
    )
    feeds = feeds_response.data or []
    if not feeds:
        print("No hay feeds activos y verificados. No se inició ninguna ejecución.")
        return

    if args.dry_run:
        print("SIMULACIÓN: no se crearán ejecuciones ni se guardarán artículos.")
        total_entries = 0
        errors = 0
        for index, feed in enumerate(feeds, start=1):
            print(f"[{index}/{len(feeds)}] {feed['feed_name']}")
            status, body, error = download_feed(feed["feed_url"])
            if error:
                errors += 1
                print(f"  HTTP: {status} | Error: {error}")
                continue
            parsed = feedparser.parse(body)
            if not parsed.version:
                errors += 1
                print("  Formato RSS/Atom no reconocido.")
                continue
            count = min(len(parsed.entries), args.limit)
            total_entries += count
            print(f"  HTTP: {status} | Formato: {parsed.version} | Entradas: {count}")
        print(f"\\nTotal de entradas encontradas: {total_entries}")
        print(f"Feeds con error: {errors}")
        return

    run_response = supabase.table("collection_runs").insert(
        {
            "status": "running",
            "trigger_type": "manual",
            "started_at": utc_now(),
            "notes": f"Recolección RSS manual; límite de {args.limit} entradas por feed.",
        }
    ).execute()
    run_id = run_response.data[0]["id"]

    total_discovered = 0
    total_created = 0
    total_errors = 0
    print(f"Feeds activos y verificados: {len(feeds)}")
    for index, feed in enumerate(feeds, start=1):
        print(f"[{index}/{len(feeds)}] {feed['feed_name']}")
        discovered, created, errors, error = process_feed(
            supabase, feed, run_id, args.limit
        )
        total_discovered += discovered
        total_created += created
        total_errors += errors
        print(f"  Entradas: {discovered} | Artículos nuevos: {created}")
        if error:
            print(f"  Error: {error}")

    if total_errors == 0:
        run_status = "succeeded"
    elif total_errors == len(feeds):
        run_status = "failed"
    else:
        run_status = "partial"

    supabase.table("collection_runs").update(
        {
            "completed_at": utc_now(),
            "status": run_status,
            "articles_discovered": total_discovered,
            "articles_created": total_created,
            "errors_count": total_errors,
        }
    ).eq("id", run_id).execute()

    print("\nResumen de recolección")
    print(f"  Ejecución: {run_id}")
    print(f"  Estado: {run_status}")
    print(f"  Entradas RSS procesadas: {total_discovered}")
    print(f"  Artículos nuevos: {total_created}")
    print(f"  Feeds con error: {total_errors}")


if __name__ == "__main__":
    main()
