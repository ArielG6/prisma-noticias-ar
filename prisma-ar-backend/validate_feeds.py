"""Valida feeds RSS/Atom registrados en Supabase.

Por defecto funciona en modo simulación: no modifica la base de datos.
Usar --apply para guardar resultados y activar solo feeds utilizables.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from typing import Any

import feedparser
import requests

from core.supabase_client import obtener_cliente_supabase


TIMEOUT_SECONDS = 20
USER_AGENT = "PrismaAR/0.1 (+https://github.com/ArielG6/prisma-noticias-ar)"
MAX_RESPONSE_BYTES = 5 * 1024 * 1024


def descargar_feed(url: str) -> tuple[int | None, bytes | None, str | None]:
    """Descarga un feed con timeout y límite de tamaño."""
    try:
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=TIMEOUT_SECONDS,
            stream=True,
            allow_redirects=True,
        ) as response:
            status_code = response.status_code
            if status_code != 200:
                return status_code, None, f"HTTP {status_code}"

            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    return status_code, None, "La respuesta supera el límite de 5 MB."
                chunks.append(chunk)

            return status_code, b"".join(chunks), None
    except requests.RequestException as exc:
        return None, None, f"{type(exc).__name__}: {exc}"


def validar_feed(feed: dict[str, Any]) -> dict[str, Any]:
    """Devuelve el resultado de validación sin escribir en Supabase."""
    status_code, body, download_error = descargar_feed(feed["feed_url"])

    result: dict[str, Any] = {
        "id": feed["id"],
        "media_outlet_id": feed["media_outlet_id"],
        "feed_name": feed["feed_name"],
        "feed_url": feed["feed_url"],
        "http_status": status_code,
        "entries": 0,
        "feed_format": None,
        "verification_status": "failed",
        "is_active": False,
        "last_error": download_error,
    }

    if download_error:
        if status_code in (403, 429):
            result["verification_status"] = "blocked"
        return result

    parsed = feedparser.parse(body)
    result["entries"] = len(parsed.entries)
    result["feed_format"] = parsed.version or None

    if not parsed.version:
        result["last_error"] = "La respuesta HTTP fue correcta, pero no se reconoció un RSS/Atom válido."
        return result

    if not parsed.entries:
        result["verification_status"] = "pending"
        result["last_error"] = "Formato RSS/Atom reconocido, pero el feed no contiene entradas."
        return result

    result["verification_status"] = "verified"
    result["is_active"] = True
    result["last_error"] = None
    return result


def guardar_resultado(supabase: Any, result: dict[str, Any]) -> None:
    """Guarda únicamente el estado y los metadatos de validación."""
    supabase.table("source_feeds").update(
        {
            "verification_status": result["verification_status"],
            "is_active": result["is_active"],
            "last_verified_at": datetime.now(timezone.utc).isoformat(),
            "last_http_status": result["http_status"],
            "last_error": result["last_error"],
        }
    ).eq("id", result["id"]).execute()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Valida feeds RSS/Atom de Prisma AR."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Guarda los resultados en Supabase y activa los feeds utilizables.",
    )
    args = parser.parse_args()

    supabase = obtener_cliente_supabase()
    response = (
        supabase.table("source_feeds")
        .select(
            "id, media_outlet_id, feed_name, feed_url, feed_type, "
            "verification_status, is_active"
        )
        .order("feed_name")
        .execute()
    )
    feeds = response.data

    if not feeds:
        print("No hay feeds registrados en source_feeds.")
        return

    mode = "APLICAR CAMBIOS" if args.apply else "SIMULACIÓN (sin cambios)"
    print(f"Modo: {mode}")
    print(f"Feeds encontrados: {len(feeds)}\n")

    results = [validar_feed(feed) for feed in feeds]

    for result in results:
        print(f"- {result['feed_name']}")
        print(f"  URL: {result['feed_url']}")
        print(
            f"  HTTP: {result['http_status']} | "
            f"Formato: {result['feed_format'] or 'no reconocido'} | "
            f"Entradas: {result['entries']}"
        )
        print(
            f"  Resultado: {result['verification_status']} | "
            f"Activo: {'sí' if result['is_active'] else 'no'}"
        )
        if result["last_error"]:
            print(f"  Observación: {result['last_error']}")

        if args.apply:
            guardar_resultado(supabase, result)
        print()

    verified = sum(r["verification_status"] == "verified" for r in results)
    pending = sum(r["verification_status"] == "pending" for r in results)
    blocked = sum(r["verification_status"] == "blocked" for r in results)
    failed = sum(r["verification_status"] == "failed" for r in results)

    print("Resumen:")
    print(f"  Verificados y aptos para activar: {verified}")
    print(f"  Pendientes (sin entradas): {pending}")
    print(f"  Bloqueados: {blocked}")
    print(f"  Fallidos: {failed}")

    if not args.apply:
        print("\nNo se modificó Supabase. Repetí con --apply para guardar estos resultados.")
    else:
        print("\nResultados guardados en Supabase.")


if __name__ == "__main__":
    main()
