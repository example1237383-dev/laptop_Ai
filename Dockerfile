# ---- build stage: compile any wheels that have no musl wheel yet -----------
FROM python:3.12-alpine AS builder
RUN echo "os-refresh 2026-12-07" && apk upgrade --no-cache \
    && apk add --no-cache gcc musl-dev python3-dev libffi-dev
WORKDIR /app
COPY requirements.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt uvicorn

# ---- runtime stage: same Alpine, only the finished virtualenv --------------
FROM python:3.12-alpine
RUN echo "os-refresh 2026-12-07" && apk upgrade --no-cache
# The runtime ships the finished virtualenv, so the bundled bootstrap installer
# (an unused, older pip wheel) is removed instead of being carried in the image,
# and the base image's own pip is upgraded past its known advisories.
RUN rm -rf /usr/local/lib/python3.12/ensurepip/_bundled \
    && python -m pip install --no-cache-dir --upgrade "pip>=26.1.2" \
    && rm -rf /root/.cache/pip
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    PORT=8000 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/appjet
# The hosted preview is a read-only demo: no file, app or system changes are allowed.
# Remove this line only for a self-hosted instance you control.
ENV JARVIS_DEMO=1
COPY . .
RUN mkdir -p /home/appjet && chown -R 10001:10001 /app /home/appjet
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
