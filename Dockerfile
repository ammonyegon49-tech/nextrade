FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Emergency maintenance entry point; do not use main:app until the security review is complete.
CMD ["sh", "-c", "uvicorn emergency_entry:app --host 0.0.0.0 --port ${PORT:-8000}"]
