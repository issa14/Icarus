# 🤖 Icarus — Docker Image
# Scalping bot intraday 100% Futures (USDS-M) sur Binance
#
# Build:
#   docker build -t icarus-scalper .
#
# Run (avec config.yaml monté):
#   docker run -it --rm -v $(pwd)/config.yaml:/app/config.yaml icarus-scalper
#
# Run (backtest):
#   docker run -it --rm -v $(pwd)/config.yaml:/app/config.yaml \
#       -v $(pwd)/icarus/cache:/app/icarus/cache \
#       icarus-scalper python run_backtest_futures.py --symbol SOL/USDT --days 30

FROM python:3.12-slim

LABEL org.opencontainers.image.title="Icarus Scalping Bot"
LABEL org.opencontainers.image.description="Bot de scalping intraday Futures 100% automatisé"
LABEL org.opencontainers.image.version="3.1"

# ── System dependencies ──
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        tini \
    && rm -rf /var/lib/apt/lists/*

# ── App directory ──
WORKDIR /app

# ── Python dependencies (cached layer) ──
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── App code ──
COPY icarus/ icarus/
COPY scripts/ scripts/
COPY main.py run_backtest.py run_backtest_futures.py run_optimizer_oos.py .

# ── Runtime ──
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "main.py"]
