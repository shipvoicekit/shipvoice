# syntax=docker/dockerfile:1.19
# One image for your LiveKit workers and for the small backend that starts them.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
@@INSTALL@@
RUN python -m livekit.agents download-files
# Your whole folder, without your keys: the containers get those from Cloudflare.
COPY --exclude=**/.env* --exclude=**/.git --exclude=**/.venv --exclude=**/node_modules --exclude=**/__pycache__ --exclude=cloudflare . .
EXPOSE 8080
# Runs your agent, and lets live calls finish when Cloudflare stops the container.
CMD ["python", "-m", "shipvoice.autoscale.cloudflare", @@AGENT@@]
