FROM python:3.11-slim
WORKDIR /app
COPY knowledge_service/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY . /app
ENV PYTHONPATH=/app/concept_engine
CMD ["uvicorn","knowledge_service.api:app","--host","0.0.0.0","--port","8000"]
