# Small, multi-arch base — works on x86 cloud VMs AND ARM Raspberry Pi.
FROM python:3.12-slim

# Don't write .pyc files; flush logs immediately so Docker captures them.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install deps first (better layer caching).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code.
COPY src/ ./src/

# Run as a non-root user for safety.
RUN useradd --create-home --uid 1000 appuser && chown -R appuser /app
USER appuser

# The SQLite state file lives here; mount a volume to persist across restarts.
VOLUME ["/app/data"]
ENV STATE_DB_PATH=/app/data/state.db

CMD ["python", "-m", "src.main"]
