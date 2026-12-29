FROM python:3.12-slim-bookworm AS base
WORKDIR /opt/myth
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN mkdir /jobs && chown 10001:10001 /jobs && chmod 770 /jobs

FROM base AS runner
COPY --chmod=644 myth/runner.py myth/worker.py ./
USER 0:10001
CMD ["python","runner.py"]

FROM base AS app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-chi-sim libstdc++6 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY release/mythbot.pyz ./
COPY plugins/ plugins/
COPY web/dist/ web/dist/
RUN chmod -R a+rX /opt/myth && python -c "import sys; sys.path.insert(0,'mythbot.pyz'); import myth.main"
USER 10001:10001
EXPOSE 8080
CMD ["python","mythbot.pyz"]
