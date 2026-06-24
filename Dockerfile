FROM python:3.12-slim

WORKDIR /app

# Install dependencies first (better layer caching)
COPY scripts/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy the app
COPY scripts/ ./scripts/

WORKDIR /app/scripts

EXPOSE 8080
# Shell form so $PORT (set by Render) is honoured; falls back to 8080 locally/Fly.
CMD uvicorn server:app --host 0.0.0.0 --port ${PORT:-8080}
