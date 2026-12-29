# docker build -t my-app examples/sipline
FROM python:3.13-slim
RUN pip install --no-cache-dir "shipvoice[sipline]" uvicorn==0.58.0
WORKDIR /app
COPY main.py ./
STOPSIGNAL SIGTERM
# exec: uvicorn replaces the shell, so the SIGTERM a host sends on a redeploy reaches it and the
# line un-registers its own Contact. Without exec, Debian's sh keeps the signal and uvicorn is killed.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080} --timeout-graceful-shutdown 10"]
