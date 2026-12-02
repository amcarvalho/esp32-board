# Use official Python image
FROM python:3.13-slim

# Set working directory
WORKDIR /app

# Copy requirements first for caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy app code
COPY main.py .
COPY esp32board/ esp32board/
COPY templates/ templates/
COPY static/ static/

# Chosen display mode is stored here; mount a volume to keep it.
RUN mkdir -p /data
VOLUME /data

# Show print() output in docker logs straight away.
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# The commit this image was built from, shown on /health. The firmware
# workflow waits for it before shipping firmware that needs this server.
# A file, not an environment variable: What's Up Docker recreates the
# container with the old container's environment, which would keep the
# previous image's value. Last, so it doesn't invalidate cached layers.
ARG GIT_COMMIT=""
RUN echo "$GIT_COMMIT" > /app/COMMIT

# gunicorn instead of Flask's development server. One worker on purpose:
# the current photo, caches, the latest screenshot and the board's last
# check-in live in memory and must be shared. Threads let the board and
# the settings page be served at the same time. Request logs go to stdout.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", \
     "--timeout", "60", "--access-logfile", "-", "main:app"]
