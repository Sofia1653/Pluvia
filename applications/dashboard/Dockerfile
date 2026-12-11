# Dashboard Streamlit. As fotos sao classificadas pela DAG de ingestao (via API), entao a imagem nao precisa de
# torch/transformers. O ARG COM_IA continua disponivel para quem quiser o classificador local.
FROM python:3.11-slim

ARG COM_IA=0
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=America/Recife
WORKDIR /app

COPY applications/dashboard/requirements.txt applications/dashboard/requirements-ia.txt applications/dashboard/
RUN pip install --no-cache-dir -r applications/dashboard/requirements.txt \
 && if [ "$COM_IA" = "1" ]; then pip install --no-cache-dir -r applications/dashboard/requirements-ia.txt; fi

COPY applications/dashboard/app.py applications/dashboard/classificador.py applications/dashboard/
# fontes.py (acesso a API, MLflow, Airflow e banco), fusao.py (a mesma regra da API) e validacao.py (marcas da validacao cruzada)
COPY src/fontes.py src/fusao.py src/validacao.py src/

EXPOSE 8501
CMD ["streamlit", "run", "applications/dashboard/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
