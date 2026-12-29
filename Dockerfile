FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
ENV STAGEGATE_DSN=postgresql://postgres:postgres@db:5432/stagegate
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
