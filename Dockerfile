FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
# PIP_INDEX_URL can be overridden at build time for networks where
# pypi.org is slow (see docker-compose.override.yml, local only).
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --timeout 120 --retries 5 \
    --index-url "$PIP_INDEX_URL" -r requirements.txt

COPY node/ ./node/

ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "node.app:app", "--host", "0.0.0.0", "--port", "8000"]
