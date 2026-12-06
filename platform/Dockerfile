FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system picker
COPY pickplot ./pickplot
COPY alembic.ini .
COPY migrations ./migrations
USER picker
CMD ["uvicorn","pickplot.api:app","--host","0.0.0.0","--port","8000"]
