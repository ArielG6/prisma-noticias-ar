import os
import json
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai import errors

load_dotenv()

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


def calcular_metricas_cluster(grupo: list[dict]) -> dict:
    total = len(grupo)
    conteo = {"izquierda": 0, "centro": 0, "derecha": 0}
    for art in grupo:
        conteo[art["sesgo"]] += 1

    pct = {
        "izquierda": round((conteo["izquierda"] / total) * 100),
        "centro": round((conteo["centro"] / total) * 100),
        "derecha": round((conteo["derecha"] / total) * 100),
    }

    blindspot = None
    if pct["izquierda"] == 0 and pct["derecha"] >= 65:
        blindspot = "derecha"
    elif pct["derecha"] == 0 and pct["izquierda"] >= 65:
        blindspot = "izquierda"

    return {
        "total_fuentes": total,
        "distribucion": pct,
        "blindspot": blindspot,
    }


def analizar_clusters_batch(clusters: list[list[dict]]) -> list[dict]:
    if not clusters:
        return []

    metricas_por_cluster = [calcular_metricas_cluster(grupo) for grupo in clusters]

    bloques_eventos = []
    for idx, grupo in enumerate(clusters, start=1):
        titulares = "\n".join(
            f"  - [{a['medio_nombre']} | {a['sesgo_detalle']}]: {a['titulo']}"
            for a in grupo
        )
        bloques_eventos.append(f"EVENTO {idx}:\n{titulares}")

    prompt = (
        "Analizá cada uno de los siguientes eventos noticiosos de medios argentinos "
        "y devolvé un elemento por cada EVENTO con su respectivo cluster_index:\n\n"
        + "\n\n".join(bloques_eventos)
        + "\n\nPara cada evento generá:\n"
        "1. cluster_index: el número exacto del EVENTO (1, 2, 3...)\n"
        "2. titulo_neutral: un título estrictamente neutral y descriptivo.\n"
        "3. resumen_hechos: resumen objetivo de 2 oraciones con los hechos centrales sin adjetivos valorativos.\n"
        "4. analisis_encuadres: análisis comparativo breve (2 oraciones) de cómo encuadran la noticia los distintos sectores ideológicos presentes.\n"
        "5. categoria: una entre Política, Economía, Sociedad, Justicia."
    )

    max_reintentos = 3
    response = None
    for intento in range(1, max_reintentos + 1):
        try:
            response = client.models.generate_content(
                model="gemini-3.8-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema={
                        "type": "OBJECT",
                        "properties": {
                            "analisis": {
                                "type": "ARRAY",
                                "items": {
                                    "type": "OBJECT",
                                    "properties": {
                                        "cluster_index": {"type": "INTEGER"},
                                        "titulo_neutral": {"type": "STRING"},
                                        "resumen_hechos": {"type": "STRING"},
                                        "analisis_encuadres": {"type": "STRING"},
                                        "categoria": {"type": "STRING"},
                                    },
                                    "required": [
                                        "cluster_index",
                                        "titulo_neutral",
                                        "resumen_hechos",
                                        "analisis_encuadres",
                                        "categoria",
                                    ],
                                },
                            }
                        },
                        "required": ["analisis"],
                    },
                    temperature=0.2,
                ),
            )
            break
        except errors.APIError as e:
            if e.code in (503, 429) and intento < max_reintentos:
                espera = 10 * intento
                print(
                    f"   Aviso ({e.code}). Reintentando en {espera}s "
                    f"(intento {intento}/{max_reintentos})..."
                )
                time.sleep(espera)
            else:
                raise

    data_ia = json.loads(response.text)
    mapa_ia = {item["cluster_index"]: item for item in data_ia.get("analisis", [])}

    eventos_procesados = []
    for idx, grupo in enumerate(clusters, start=1):
        metricas = metricas_por_cluster[idx - 1]
        ia_item = mapa_ia.get(idx)

        if ia_item:
            eventos_procesados.append({
                "id": idx,
                "titulo": ia_item["titulo_neutral"],
                "resumen": ia_item["resumen_hechos"],
                "analisis_ia": ia_item["analisis_encuadres"],
                "categoria": ia_item["categoria"],
                **metricas,
                "articulos": grupo,
            })
        else:
            eventos_procesados.append({
                "id": idx,
                "titulo": grupo[0]["titulo"],
                "resumen": grupo[0]["bajada"] or grupo[0]["titulo"],
                "analisis_ia": "Análisis no disponible en la respuesta del lote.",
                "categoria": "Sociedad",
                **metricas,
                "articulos": grupo,
            })

    return eventos_procesados