"""Incremental, batch-oriented editorial classifier for Prisma AR."""
from __future__ import annotations
import argparse
import json
import os
import sys
from urllib.parse import quote
import requests
from dotenv import load_dotenv
from core.supabase_client import BACKEND_DIR, obtener_cliente_supabase

PROMPT_VERSION = "editorial-v1"
PROVIDER = "gemini"
CATEGORY_IDS = {"politica": 1, "economia": 2, "sociedad": 3}
VALID_TYPES = {"news", "analysis", "opinion_only", "service", "entertainment", "sports", "culture", "other"}
EXCLUDED_TYPES = {"opinion_only", "service", "entertainment", "sports", "culture"}
MIN_CONFIDENCE = 0.70
load_dotenv(BACKEND_DIR / ".env")

def model_config():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    model = os.getenv("GEMINI_MODEL", "").strip()
    if not key:
        raise RuntimeError("Falta GEMINI_API_KEY en prisma-ar-backend/.env.")
    if not model:
        raise RuntimeError("Falta GEMINI_MODEL. Elegí en AI Studio un modelo habilitado para tu nivel de uso.")
    return key, model

def get_backlog(db, limit):
    return db.rpc("prisma_get_classification_backlog", {"p_limit": limit}).execute().data or []

def make_prompt(items):
    compact = [{"article_id": x["article_id"], "title": (x.get("title") or "")[:700],
                "summary": (x.get("summary") or "")[:1800], "published_at": x.get("published_at")}
               for x in items]
    return """Sos el clasificador editorial de Prisma AR. Usá exclusivamente título,
resumen y fecha. No infieras orientación ideológica ni uses el medio como criterio.

ALCANCE: acontecimientos de Argentina en Política, Economía y Sociedad.
Hechos internacionales solo si hay conexión o consecuencia concreta para Argentina.
news: noticia informativa. analysis: análisis periodístico ligado a un acontecimiento
concreto y con contenido informativo; se admite aunque incluya interpretación o
declaraciones. opinion_only: propósito principal expresar opinión del autor/editorial
sin cobertura informativa sustantiva. service: servicios al lector (horóscopo, guía
turística casual, juegos de azar). entertainment, sports y culture son contenidos
independientes fuera del alcance. other: tipo dudoso o insuficiente.

REGLAS: elegí relevance_status (relevant/not_relevant/needs_review), content_type
(news/analysis/opinion_only/service/entertainment/sports/culture/other), category
(politica/economia/sociedad/null), confidence 0..1, rationale breve en español y
review_note o null. Solo relevant lleva categoría. opinion_only, service,
entertainment, sports y culture nunca son relevant. No excluyas noticias por incluir
declaraciones, críticas o interpretaciones. Si hay duda o falta información, needs_review.
Devolvé un resultado por artículo, conservando article_id. Respondé solo JSON:
{"classifications":[{"article_id":"UUID","relevance_status":"relevant|not_relevant|needs_review","content_type":"news|analysis|opinion_only|service|entertainment|sports|culture|other","category":"politica|economia|sociedad|null","confidence":0.0,"rationale":"...","review_note":null}]}

ARTÍCULOS:
""" + json.dumps(compact, ensure_ascii=False)

def call_model(items, key, model):
    url = "https://generativelanguage.googleapis.com/v1beta/models/" + quote(model, safe="") + ":generateContent"
    response = requests.post(url, params={"key": key},
        headers={"Content-Type": "application/json"},
        json={"contents": [{"role": "user", "parts": [{"text": make_prompt(items)}]}],
              "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}},
        timeout=90)
    if response.status_code == 429:
        raise RuntimeError("Gemini HTTP 429: límite alcanzado. Se detiene sin reintentos.")
    if response.status_code >= 400:
        raise RuntimeError("Gemini HTTP " + str(response.status_code) + ": " + response.text[:1000])
    payload = response.json()
    try:
        raw_text = payload["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Gemini no devolvió JSON utilizable.") from exc
    parsed = json.loads(raw_text)
    usage = payload.get("usageMetadata") or {}
    tokens = {k: int(usage.get(src) or 0) for k, src in
              (("input", "promptTokenCount"), ("output", "candidatesTokenCount"), ("total", "totalTokenCount"))}
    results = parsed.get("classifications")
    if not isinstance(results, list):
        raise RuntimeError("La respuesta no contiene classifications.")
    return results, tokens

def normalize(raw, article, model):
    status, kind, category = raw.get("relevance_status"), raw.get("content_type"), raw.get("category")
    try:
        confidence = float(raw.get("confidence"))
        if not 0 <= confidence <= 1:
            confidence = 0.0
    except (TypeError, ValueError):
        confidence = 0.0
    rationale = str(raw.get("rationale") or "").strip()[:1000]
    note = str(raw.get("review_note") or "").strip()[:1000] or None
    if status not in {"relevant", "not_relevant", "needs_review"}:
        status, note = "needs_review", note or "Estado inválido."
    if kind not in VALID_TYPES:
        kind, status, note = "other", "needs_review", note or "Tipo inválido."
    if kind in EXCLUDED_TYPES:
        status, category = "not_relevant", None
    if status == "relevant" and category not in CATEGORY_IDS:
        status, category, note = "needs_review", None, note or "Categoría no válida."
    if status == "relevant" and confidence < MIN_CONFIDENCE:
        status, category = "needs_review", None
        note = note or "Confianza inferior al umbral de 0.70."
    if not rationale:
        status, category = "needs_review", None
        rationale, note = "Justificación insuficiente.", note or "Falta rationale."
    return {
        "article_id": article["article_id"], "article_version_id": article["article_version_id"],
        "relevance_status": status, "content_type": kind,
        "category_id": CATEGORY_IDS[category] if status == "relevant" else None,
        "rationale": rationale, "confidence": round(confidence, 3), "review_note": note,
        "classifier_provider": PROVIDER, "classifier_model": model, "prompt_version": PROMPT_VERSION,
    }

def classify(batch, key, model):
    raw_results, tokens = call_model(batch, key, model)
    expected = {x["article_id"]: x for x in batch}
    by_id = {}
    for row in raw_results:
        aid = row.get("article_id")
        if aid in expected and aid not in by_id:
            by_id[aid] = row
    output = []
    for aid, article in expected.items():
        raw = by_id.get(aid) or {
            "relevance_status": "needs_review", "content_type": "other", "confidence": 0,
            "rationale": "El modelo omitió este artículo.", "review_note": "Respuesta incompleta.",
            "category": None}
        output.append(normalize(raw, article, model))
    return output, tokens

def show_counts(rows):
    counts = {x: 0 for x in ("relevant", "not_relevant", "needs_review")}
    cats = {x: 0 for x in CATEGORY_IDS}
    for row in rows:
        counts[row["relevance_status"]] += 1
        for code, cid in CATEGORY_IDS.items():
            if row["category_id"] == cid:
                cats[code] += 1
    print("  Relevantes:", counts["relevant"], "| No relevantes:", counts["not_relevant"],
          "| Revisión:", counts["needs_review"])
    print("  Categorías:", cats)

def main():
    parser = argparse.ArgumentParser(description="Clasificador editorial incremental Prisma AR.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true", help="Consulta backlog; no usa IA ni escribe.")
    modes.add_argument("--preview-model", action="store_true", help="Una llamada IA; no escribe.")
    modes.add_argument("--apply", action="store_true", help="Clasifica y guarda por lotes.")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--max-model-calls", type=int, default=2)
    parser.add_argument("--daily-call-limit", type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.limit <= 500:
        parser.error("--limit debe estar entre 1 y 500.")
    if not 1 <= args.batch_size <= 25:
        parser.error("--batch-size debe estar entre 1 y 25.")
    if not 1 <= args.max_model_calls <= 20:
        parser.error("--max-model-calls debe estar entre 1 y 20.")
    if not 1 <= args.daily_call_limit <= 100:
        parser.error("--daily-call-limit debe estar entre 1 y 100.")

    db = obtener_cliente_supabase()
    pending = get_backlog(db, args.limit)
    print("Artículos pendientes:", len(pending), "(máximo solicitado:", args.limit, ")")
    if not pending:
        print("No hay artículos pendientes.")
        return
    if args.dry_run or not (args.preview_model or args.apply):
        print("SIMULACIÓN: no se llamó a IA ni se modificó Supabase.")
        for row in pending[:5]:
            print("-", row["article_id"], "|", (row.get("title") or "")[:140])
        if len(pending) > 5:
            print("... y", len(pending) - 5, "más.")
        print("Para probar una llamada sin guardar: --preview-model")
        return

    key, model = model_config()
    max_calls = min(1 if args.preview_model else args.max_model_calls, args.daily_call_limit)
    selected = pending[:min(len(pending), args.batch_size * max_calls)]
    required_calls = (len(selected) + args.batch_size - 1) // args.batch_size
    reservation = db.rpc("prisma_reserve_classification_calls", {
        "p_requested": required_calls, "p_daily_limit": args.daily_call_limit
    }).execute()
    print("Modelo:", model, "| artículos:", len(selected), "| llamadas reservadas:", required_calls)
    print("Llamadas reservadas hoy (UTC):", reservation.data)
    all_rows, totals = [], {"input": 0, "output": 0, "total": 0}
    for offset in range(0, len(selected), args.batch_size):
        batch = selected[offset:offset + args.batch_size]
        print("Lote", offset // args.batch_size + 1, "-", len(batch), "artículos")
        rows, tokens = classify(batch, key, model)
        all_rows.extend(rows)
        for k in totals:
            totals[k] += tokens[k]
        show_counts(rows)
        if args.apply:
            saved = db.rpc("prisma_save_article_classifications", {"p_items": rows}).execute()
            print("  Clasificaciones guardadas:", saved.data)

    print("\nResumen del proceso")
    show_counts(all_rows)
    print("Tokens informados por el proveedor:", totals)
    print("Llamadas realizadas:", (len(selected) + args.batch_size - 1) // args.batch_size)
    if args.preview_model:
        print("Vista previa sin escrituras. Revisá el resultado antes de usar --apply.")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrumpido. No se iniciarán nuevos lotes.")
        sys.exit(130)
    except Exception as exc:
        print("\nERROR:", type(exc).__name__ + ":", exc, file=sys.stderr)
        sys.exit(1)
