"""Configuración centralizada del cliente de Supabase.

La clave de servidor se lee exclusivamente desde el entorno del backend.
Nunca debe utilizarse desde el frontend ni subirse al repositorio.
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from supabase import Client, create_client


BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")


def obtener_cliente_supabase() -> Client:
    """Construye un cliente Supabase usando credenciales del backend."""
    url = os.getenv("SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

    if not url:
        raise RuntimeError(
            "Falta SUPABASE_URL. Configurala en prisma-ar-backend/.env."
        )

    if not service_key:
        raise RuntimeError(
            "Falta SUPABASE_SERVICE_ROLE_KEY. Configurala en "
            "prisma-ar-backend/.env usando una clave secreta de servidor."
        )

    return create_client(url, service_key)
