FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 ADVENT_DATA_DIR=/data ADVENT_HOST=0.0.0.0
RUN groupadd --gid 10001 advent && useradd --uid 10001 --gid advent advent \
    && mkdir /data && chown advent:advent /data
COPY app.py storage.py activities.json ./
COPY static ./static
USER advent
EXPOSE 8080
CMD ["python", "app.py"]