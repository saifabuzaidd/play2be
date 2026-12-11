# Play2Be backend API. Build from the repository root so packages/contracts and the portal are included:
#   docker build -f services/backend-api/Dockerfile -t play2be-api .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAY2BE_DATA_DIR=/data

WORKDIR /srv/play2be

COPY services/backend-api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt "pymysql>=1.1" "psycopg[binary]>=3.1"

COPY services/backend-api/ /srv/play2be/services/backend-api/
COPY packages/ /srv/play2be/packages/
COPY apps/teacher-dashboard/ /srv/play2be/apps/teacher-dashboard/

WORKDIR /srv/play2be/services/backend-api
RUN useradd --system --create-home play2be && mkdir -p /data && chown -R play2be /data /srv/play2be
USER play2be
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/version',timeout=4)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
