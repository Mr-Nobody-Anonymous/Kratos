# Deployment recipe, not a claim that native ROS/PX4/AirSim images were built here.
FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 KRATOS_DATA_DIR=/data KRATOS_ROOT=/sources
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --uid 10001 --create-home kratos && mkdir /data && chown kratos /data
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health',timeout=3)"
CMD ["kratos", "serve", "--host", "0.0.0.0", "--port", "8080"]
