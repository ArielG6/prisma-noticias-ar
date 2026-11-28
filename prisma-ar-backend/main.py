import json
from datetime import datetime
from dotenv import load_dotenv
from core.fetcher import recolectar_noticias
from core.clusterer import agrupar_noticias
from core.analyzer import analizar_cluster

load_dotenv()

def ejecutar_pipeline():
    print("1. Recolectando feeds RSS de medios argentinos...")
    articulos = recolectar_noticias(limite_por_feed=15)
    print(f"   -> {len(articulos)} artículos descargados.")

    print("2. Agrupando noticias por similitud semántica...")
    clusters = agrupar_noticias(articulos, umbral_distancia=0.42)
    print(f"   -> {len(clusters)} temas en común detectados.")

    print("3. Generando análisis neutral y métricas de sesgo...")
    eventos_procesados = []
    for idx, grupo in enumerate(clusters[:20], start=1):  # Top 20 temas
        try:
            evento = analizar_cluster(grupo)
            evento["id"] = idx
            eventos_procesados.append(evento)
        except Exception as e:
            print(f"   Error procesando cluster {idx}: {e}")

    salida = {
        "ultima_actualizacion": datetime.now().isoformat(),
        "total_eventos": len(eventos_procesados),
        "eventos": eventos_procesados
    }

    with open("data/noticias.json", "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)

    print("Proceso finalizado. Archivo guardado en data/noticias.json")

if __name__ == "__main__":
    ejecutar_pipeline()