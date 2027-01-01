# One image for the workers and the backend. The worker runs the default command; the
# backend's Durable Object starts uvicorn with backend:app instead.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN pip install "shipvoice[autoscale]==0.32.0" "livekit-agents==1.9.6" "livekit-plugins-silero==1.9.6" "uvicorn==0.58.0"
RUN python -c "from livekit.plugins import silero; silero.VAD.load()"
COPY agent.py backend.py ./
EXPOSE 8080
# Health check, keep-alive, drain on SIGTERM and exit report around your agent
CMD ["python", "-m", "shipvoice.autoscale.cloudflare", "agent.py"]
