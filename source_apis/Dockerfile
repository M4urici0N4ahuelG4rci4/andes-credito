FROM python:3.12-slim
WORKDIR /srv
COPY source_apis/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY source_apis/ source_apis/
EXPOSE 8000
# La API necesita el esquema de Postgres creado (lo crea `make seed`).
CMD ["gunicorn", "-w", "2", "-k", "uvicorn.workers.UvicornWorker", "-b", "0.0.0.0:8000", "source_apis.app.main:app"]
