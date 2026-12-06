FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/pickplot
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system picker
COPY alembic.ini pyproject.toml ./
COPY app ./app
COPY scripts ./scripts
COPY migrations ./migrations

FROM base AS test
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
USER picker
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS runtime
USER picker
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
