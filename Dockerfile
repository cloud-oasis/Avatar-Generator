FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gateway_postgres.py .
ENV AI_KEY=your-ai-key-here
ENV DATA_DIR=/app/data
ENV PORT=8000
RUN mkdir -p /app/data
EXPOSE 8000
CMD uvicorn gateway_postgres:app --host 0.0.0.0 --port ${PORT}
