FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY icarus/ icarus/
COPY main.py .

# Un conteneur compromis ne doit pas être root ; /data est le seul endroit inscriptible.
RUN useradd --uid 10001 icarus && mkdir /data && chown icarus /data
USER icarus
VOLUME /data
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

HEALTHCHECK --interval=60s --timeout=10s --start-period=180s CMD \
    ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health', timeout=8)"]
# Forme exec : SIGTERM atteint Python, qui s'arrête proprement.
CMD ["python", "main.py", "--host", "0.0.0.0", "--db", "/data/icarus.db"]
