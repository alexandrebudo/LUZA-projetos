FROM python:3.12-slim

# Versão = commit curto, passada pelo CD; aparece em GET /health (rastreabilidade e verificação no cluster)
ARG APP_VERSION=dev

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_VERSION=${APP_VERSION} \
    DATABASE_URL=sqlite:////data/cadastro.db

# Atualizações de segurança do Debian: a imagem base pode estar atrás dos patches (Trivy barra HIGH corrigível)
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd --uid 10001 --create-home app \
 && mkdir -p /data && chown app /data
COPY app ./app

USER 10001
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--no-access-log"]
