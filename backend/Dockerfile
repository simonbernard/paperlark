FROM python:3.12-slim

WORKDIR /srv
COPY pyproject.toml ./
COPY paperlark ./paperlark
COPY alembic.ini ./
COPY migrations ./migrations
RUN pip install --no-cache-dir .

# app und worker teilen sich dieses Image, der Startbefehl kommt aus docker-compose.yml
CMD ["uvicorn", "paperlark.main:app", "--host", "0.0.0.0", "--port", "8000"]
