FROM python:3.12-alpine
# The date keys the build cache so this layer installs today's OS fixes; AppJet keeps it current on deploy.
RUN echo "os-refresh 2026-12-07" && apk upgrade --no-cache
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt uvicorn
COPY . .
ENV PORT=8000
ENV PYTHONUNBUFFERED=1
# The hosted preview is a read-only demo: no file, app or system changes are allowed.
# Remove this line only for a self-hosted instance you control.
ENV JARVIS_DEMO=1
EXPOSE 8000
RUN mkdir -p /app /home/appjet && chown -R 10001:10001 /app /home/appjet
ENV HOME=/home/appjet
USER 10001:10001
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
