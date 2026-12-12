FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
FROM base AS app
COPY manage.py .
COPY config/ config/
COPY accounts/ accounts/
COPY prices/ prices/

EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]

FROM base AS tests
RUN apt-get update && apt-get install -y --no-install-recommends chromium chromium-driver \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-dev.txt requirements-chrome.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY --from=app /app /app
COPY pytest.ini pyproject.toml ./
COPY parser/ parser/
COPY tests/ tests/
ENV PRICEWATCH_TEST_SELENIUM=1
