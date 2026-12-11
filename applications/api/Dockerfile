FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=America/Recife
WORKDIR /app

COPY applications/api/requirements.txt api/requirements.txt
RUN pip install --no-cache-dir -r api/requirements.txt

COPY applications/api/ /app/api/
COPY src/ /app/src/
COPY applications/dashboard/classificador.py /app/src/classificador.py
# front-end web (HTML, CSS e JavaScript puros): a API o serve em /
COPY frontend/ /app/frontend/

ENV PYTHONPATH=/app/src

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]