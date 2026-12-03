# Aura in a container. Build and run:
#   docker build -t aura .
#   docker run --rm -p 127.0.0.1:8000:8000 aura
# then open http://127.0.0.1:8000
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AURA_HOST=0.0.0.0 \
    AURA_NO_BROWSER=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The application, the supplied input pack, and the evaluation set (the page lists its questions).
COPY aura/ aura/
COPY input/ input/
COPY eval/ eval/

RUN useradd --create-home aura && chown -R aura /app
USER aura

EXPOSE 8000
CMD ["python", "-m", "aura"]
