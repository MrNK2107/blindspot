FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MPLBACKEND=Agg

WORKDIR /app
COPY pyproject.toml README.md requirements-lock.txt ./
COPY blindspot ./blindspot
RUN pip install --no-cache-dir -r requirements-lock.txt && pip install --no-cache-dir ".[dev]"
COPY tests ./tests
COPY docs ./docs
COPY scripts ./scripts

# Default: regenerate a quick task set, validate it through every gate, score the
# oracle / random baselines (no API key needed) and build the report.
# Real models: pass GEMINI_API_KEY or OLLAMA_HOST and add --models.
CMD ["blindspot", "all", "--quick", "--out", "/app/out"]
