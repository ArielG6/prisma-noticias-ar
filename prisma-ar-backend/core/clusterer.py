from sentence_transformers import SentenceTransformer
from sklearn.cluster import AgglomerativeClustering
import numpy as np

# Se descarga automáticamente la primera vez (~420 MB)
modelo_embeddings = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")

def agrupar_noticias(articulos: list[dict], umbral_distancia: float = 0.42) -> list[list[dict]]:
    if not articulos:
        return []

    textos = [f"{a['titulo']}. {a['bajada']}" for a in articulos]
    embeddings = modelo_embeddings.encode(textos, normalize_embeddings=True)

    # AgglomerativeClustering con distancia coseno agrupa sin requerir saber el N° de temas
    clustering = AgglomerativeClustering(
        n_clusters=None,
        metric="cosine",
        linkage="average",
        distance_threshold=umbral_distancia
    )
    etiquetas = clustering.fit_predict(embeddings)

    grupos = {}
    for idx, etiqueta in enumerate(etiquetas):
        grupos.setdefault(etiqueta, []).append(articulos[idx])

    # Filtrar grupos que tengan al menos 2 notas (o más de 1 medio distinto)
    clusters_validos = []
    for grupo in grupos.values():
        medios_unicos = {item["medio_id"] for item in grupo}
        if len(medios_unicos) >= 2:
            clusters_validos.append(grupo)

    # Ordenar por cantidad de cobertura (más medios primero)
    clusters_validos.sort(key=len, reverse=True)
    return clusters_validos