FROM python:3.12-slim

WORKDIR /srv
COPY pyproject.toml ./
COPY paperlark ./paperlark
COPY alembic.ini ./
COPY migrations ./migrations
RUN pip install --no-cache-dir .

# app and worker share this image; the start command comes from docker-compose.yml
CMD ["uvicorn", "paperlark.main:app", "--host", "0.0.0.0", "--port", "8000"]
