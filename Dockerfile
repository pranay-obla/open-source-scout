# Multi-stage, non-root image.
# Build stage: install the Python dependencies into a virtualenv that can be copied as one folder.
FROM python:3.13-slim AS build
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Runtime stage
FROM python:3.13-slim
WORKDIR /app

# Node.js runs the filesystem MCP server; installing it here avoids an npx download on every cold start.
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm \
    && npm install -g @modelcontextprotocol/server-filesystem@2026.8.31 \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

# A virtualenv instead of `pip install --user`: /root/.local would be unreadable by the non-root user below.
COPY --from=build /opt/venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

COPY . .
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
CMD ["python", "main.py"]
