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

# Expose the port
EXPOSE 8000

# Run Flask
CMD ["python", "main.py"]
