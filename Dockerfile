FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY . .
RUN uv sync --frozen --no-dev
ENV ENVIRONMENT=production PORT=8000
EXPOSE 8000
CMD ["uv", "run", "python", "server.py"]
