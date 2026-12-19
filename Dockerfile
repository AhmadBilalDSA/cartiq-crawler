# Build stage
FROM python:3.12-slim as builder

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

# Set work directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    wget \
    && rm -rf /var/lib/apt/lists/*

# Install Poetry
RUN pip install poetry

# Copy only requirements to cache them in docker layer
COPY pyproject.toml poetry.lock* /app/

# Project initialization:
RUN poetry config virtualenvs.in-project true \
    && poetry install --no-interaction --no-ansi --no-root

# Serving stage
FROM python:3.12-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE 1
ENV PYTHONUNBUFFERED 1

# Set work directory
WORKDIR /app

# Install system dependencies and PM2
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    curl \
    pgbouncer \
    wget \
    && curl -fsSL https://deb.nodesource.com/setup_18.x | bash - \
    && apt-get install -y nodejs \
    && npm install pm2 -g \
    && rm -rf /var/lib/apt/lists/*

# Copy the virtual environment from the builder stage
COPY --from=builder /app/.venv /app/.venv

# Copy project
COPY app /app/app
COPY scripts/* /app/
COPY start.sh /app/start.sh
COPY ecosystem.config.json /app/ecosystem.config.json
COPY update_database_url.py /app/update_database_url.py
COPY pgbouncer.ini /app/pgbouncer.ini
COPY generate_userlist.sh /app/generate_userlist.sh

# Download a default LLM model (you can change this to your preferred model)
# Using a smaller model for demonstration - replace with your preferred GGUF model
RUN mkdir -p /app/models \
    && wget -O /app/models/tinyllama.gguf https://huggingface.co/TheBloke/TinyLlama-1.1B-Chat-v1.0-GGUF/resolve/main/tinyllama-1.1b-chat-v1.0.Q4_K_M.gguf?download=true \
    && echo "LLM_MODEL_PATH=/app/models/tinyllama.gguf" >> /app/.env

# Make sure the app directory is in the Python path
ENV PYTHONPATH=/app

# Activate the virtual environment
ENV PATH="/app/.venv/bin:$PATH"

RUN chmod +x /app/start.sh

# Add these lines after installing pgbouncer in your existing Dockerfile
RUN if ! getent group postgres > /dev/null; then groupadd -r postgres; fi \
    && if ! getent passwd postgres > /dev/null; then useradd -r -g postgres postgres; fi \
    && mkdir -p /etc/pgbouncer /var/log/pgbouncer /var/run/pgbouncer \
    && chown postgres:postgres /etc/pgbouncer /var/log/pgbouncer /var/run/pgbouncer \
    && chmod 755 /etc/pgbouncer /var/log/pgbouncer /var/run/pgbouncer

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
CMD curl --fail --silent http://localhost:8000/monitoring/live || exit 1
# Run the application
CMD ["/app/start.sh"]