# CD Tracker en Docker (p. ej. en un NAS), funcionando siempre.
# Los datos (base de datos, portadas y token de Discogs) van en /datos,
# que se monta desde una carpeta del NAS (ver compose.yaml).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CDTRACKER_HOST=0.0.0.0 \
    CDTRACKER_PUERTO=8765 \
    CDTRACKER_DATOS=/datos \
    TZ=Europe/Madrid

WORKDIR /app
COPY . .

# Qué versión es (la pone GitHub al construirla); sale en el Registro al arrancar
ARG VERSION=local
ENV CDTRACKER_VERSION=$VERSION

VOLUME /datos
EXPOSE 8765
# Ctrl+C: la web se para limpiamente
STOPSIGNAL SIGINT
CMD ["python", "cdtracker.py", "web"]
