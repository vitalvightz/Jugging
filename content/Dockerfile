# Build from the repository root:
#   docker build -f content/Dockerfile --build-arg UID=$(id -u) --build-arg GID=$(id -g) -t unlxck-content:1.0 .
# Pure Python 3.11 standard library + system Chromium for 1080x1350 & 1080x1920 headless rendering.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CONTENT_CHROME_BIN=/usr/bin/chromium \
    CONTENT_DATA_DIR=/data

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends chromium \
    && rm -rf /var/lib/apt/lists/*

COPY web/public/brand /app/web/public/brand
COPY outreach/__init__.py outreach/notion.py /app/outreach/
COPY tools/sync_notion_followups.py tools/notion_warm_review.json /app/tools/
COPY content /app/content

ARG UID=1000
ARG GID=1000
RUN groupadd -g ${GID} content && useradd -u ${UID} -g ${GID} -m content
USER content

EXPOSE 8090

ENTRYPOINT ["python", "-m", "content.run"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8090"]
