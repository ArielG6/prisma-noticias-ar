import os
import json
from google import genai
from pydantic import BaseModel

client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

class ResumenEvento(BaseModel):
    titulo_neutral: str
    resumen_hechos: str
    analisis_encuadres: str
    categoria: str

def analizar_cluster(grupo: list[dict]) -> dict:
    total = len(grupo)
    conteo = {"izquierda": 0, "centro": 0, "derecha": 0}
    for art in grupo:
        conteo[art["sesgo"]] += 1

    pct = {
        "izquierda": round((conteo["izquierda"] / total) * 100),
        "centro": round((conteo["centro"] / total) * 100),
        "derecha": round((conteo["derecha"] / total) * 100),
    }

    # Detección de Blindspot (Punto Ciego)
    blindspot = None
    if pct["izquierda"] == 0 and pct["derecha"] >= 65:
        blindspot = "derecha"  # Ignorado por medios de izquierda/progresistas
    elif pct["derecha"] == 0 and pct["izquierda"] >= 65:
        blindspot = "izquierda"  # Ignorado por medios de derecha/liberales

    # Preparar prompt para síntesis neutral
    listado_titulares = "\n".join(
        [f"- [{a['medio_nombre']} | {a['sesgo_detalle']}]: {a['titulo']}" for a in grupo]
    )

    prompt = f"""
    Analizá los siguientes titulares de distintos medios argentinos sobre un mismo evento:
    {listado_titulares}

    Generá:
    1. Un título estrictamente neutral y descriptivo.
    2. Un resumen objetivo de 2 oraciones con los hechos centrales sin adjetivos valorativos.
    3. Un breve análisis comparativo (2 oraciones) explicando cómo enfocan o encuadran la noticia los distintos sectores ideológicos presentes.
    4. Una categoría entre: Política, Economía, Sociedad, Justicia.
    """

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": ResumenEvento,
            "temperature": 0.2
        }
    )

    ia_data = json.loads(response.text)

    return {
        "titulo": ia_data["titulo_neutral"],
        "resumen": ia_data["resumen_hechos"],
        "analisis_ia": ia_data["analisis_encuadres"],
        "categoria": ia_data["categoria"],
        "total_fuentes": total,
        "distribucion": pct,
        "blindspot": blindspot,
        "articulos": grupo
    }