# Imagen de la API de prórrogas.
# Construir:  docker compose build
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# Dependencias primero para aprovechar la caché de capas
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Solo lo que la API necesita para correr
COPY run.py schema.sql ./
COPY app app

# Usuario no root (B3)
RUN addgroup --system api && adduser --system --ingroup api api \
    && chown -R api:api /srv
USER api

EXPOSE 8000

# Dentro del contenedor hay que escuchar en 0.0.0.0 para que el puerto se publique
ENV HOST=0.0.0.0 PORT=8000

CMD ["python", "run.py"]
