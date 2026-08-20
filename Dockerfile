FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src

RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 1000 appuser

USER appuser

ENV GIGACHAT_PROXY_HOST=0.0.0.0
ENV GIGACHAT_PROXY_PORT=8080
ENV PYTHONUNBUFFERED=1

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('GIGACHAT_PROXY_PORT','8080'))"

CMD ["gigachat-openai-proxy"]
