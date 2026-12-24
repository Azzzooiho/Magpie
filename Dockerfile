FROM python:3.13-slim
RUN useradd --system --uid 6247 --home-dir /data --shell /usr/sbin/nologin magpie \
 && install -d -o magpie -g magpie -m 700 /data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY pyproject.toml README.md ./
COPY magpie magpie
RUN pip install --no-cache-dir --disable-pip-version-check --no-deps .
# Data, backups and the .env with your keys all live in /data.
ENV MAGPIE_DATA_DIR=/data MAGPIE_ENV_FILE=/data/.env MAGPIE_PORT=6247 PYTHONDONTWRITEBYTECODE=1
USER magpie
WORKDIR /data
VOLUME /data
EXPOSE 6247
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:6247/alive', timeout=4)"]
CMD ["python", "-P", "-m", "magpie", "serve"]
