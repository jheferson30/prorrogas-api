"""Arranca la API en tu equipo: python run.py  ->  http://127.0.0.1:8000"""
import uvicorn

from app.config import HOST, PORT
from app.main import crear_app

if __name__ == "__main__":
    uvicorn.run(crear_app(), host=HOST, port=PORT, log_level="info")
