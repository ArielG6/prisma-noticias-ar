import feedparser
from bs4 import BeautifulSoup
from config.medios import MEDIOS_ARGENTINA

def limpiar_html(texto: str) -> str:
    if not texto:
        return ""
    return BeautifulSoup(texto, "html.parser").get_text(separator=" ", strip=True)

def recolectar_noticias(limite_por_feed: int = 15) -> list[dict]:
    articulos = []
    urls_vistas = set()

    for medio in MEDIOS_ARGENTINA:
        for url_rss in medio["rss"]:
            try:
                feed = feedparser.parse(url_rss)
                for entry in feed.entries[:limite_por_feed]:
                    link = entry.get("link", "")
                    if not link or link in urls_vistas:
                        continue
                    urls_vistas.add(link)

                    titulo = limpiar_html(entry.get("title", ""))
                    bajada = limpiar_html(entry.get("summary", ""))

                    if titulo:
                        articulos.append({
                            "medio_id": medio["id"],
                            "medio_nombre": medio["nombre"],
                            "sesgo": medio["sesgo"],
                            "sesgo_detalle": medio["sesgo_detalle"],
                            "titulo": titulo,
                            "bajada": bajada[:300],
                            "url": link,
                            "publicado": entry.get("published", "")
                        })
            except Exception as e:
                print(f"Error leyendo {url_rss}: {e}")

    return articulos