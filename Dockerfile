FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["sh", "-c", "MCP_URL=http://127.0.0.1:${PORT:-8000}/mcp uvicorn server:app --host 0.0.0.0 --port ${PORT:-8000}"]
