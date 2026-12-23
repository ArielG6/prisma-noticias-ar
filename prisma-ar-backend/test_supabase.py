"""Prueba de conexión y lectura básica; no modifica datos."""
from core.supabase_client import obtener_cliente_supabase


def probar_conexion() -> None:
    print("Conectando con Supabase...")
    supabase = obtener_cliente_supabase()

    print("\n1. Consultando medios...")
    medios = (
        supabase.table("media_outlets")
        .select("id, name, slug")
        .limit(5)
        .execute()
    )
    print(f"   Medios encontrados (muestra): {len(medios.data)}")
    for medio in medios.data:
        print(f"   - {medio['name']} ({medio['slug']})")

    print("\n2. Consultando feeds...")
    feeds = (
        supabase.table("source_feeds")
        .select("id, feed_name, verification_status, is_active")
        .limit(20)
        .execute()
    )
    print(f"   Feeds encontrados (muestra): {len(feeds.data)}")
    activos = sum(1 for feed in feeds.data if feed["is_active"])
    print(f"   Feeds activos en la muestra: {activos}")

    print("\n3. Consultando categorías...")
    categorias = (
        supabase.table("categories")
        .select("id, name, code")
        .order("id")
        .execute()
    )
    for categoria in categorias.data:
        print(f"   - {categoria['name']} ({categoria['code']})")

    print("\nConexión y consultas de solo lectura exitosas.")


if __name__ == "__main__":
    probar_conexion()
