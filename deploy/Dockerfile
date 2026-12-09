FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/serveur
COPY serveur/requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir -r /tmp/requirements.lock
COPY serveur/ /app/serveur/
COPY talk/frames.py talk/vad.py talk/talklog.py /app/talk/
RUN useradd -u 1000 -M -d /app oura && rm -rf /app/serveur/tests /app/serveur/__pycache__
USER oura
EXPOSE 8091
CMD ["uvicorn", "oura_web:app", "--host", "0.0.0.0", "--port", "8091", "--proxy-headers", "--forwarded-allow-ips", "*"]
