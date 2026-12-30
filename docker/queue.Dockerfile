# The call queue's backend on its own: 'shipvoice-sdk queue serve' in a container.
#
#   docker build -f docker/queue.Dockerfile -t shipvoice-queue .
#   docker run -p 8090:8090 -e SHIPVOICE_QUEUE_TOKEN=... \
#     -e SHIPVOICE_QUEUE_DB=postgresql://user:pass@host:5432/db shipvoice-queue front-desk --seats 8
#
# Add SHIPVOICE_QUEUE_SIP_TRUNK, SHIPVOICE_QUEUE_AGENT and LIVEKIT_URL / _API_KEY /
# _API_SECRET for callbacks, and SHIPVOICE_QUEUE_WEBHOOK_URL / _SECRET for webhooks.
FROM python:3.12.11-slim-bookworm
RUN useradd --create-home --uid 10001 queue
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[queue]" && rm -rf /src
USER queue
WORKDIR /home/queue
EXPOSE 8090
ENTRYPOINT ["shipvoice-sdk", "queue", "serve", "--host", "0.0.0.0", "--port", "8090", "--workers", "2"]
