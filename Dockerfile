FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# L'agent exécute du code écrit par un modèle : jamais en root.
RUN useradd --create-home medic && mkdir -p sorties && chown medic sorties
USER medic
ENTRYPOINT ["python", "-m", "medic"]
CMD ["--help"]
