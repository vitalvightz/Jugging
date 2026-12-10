# Build from the repository root:  docker build -f outreach/Dockerfile -t unlxck-outreach:2.0 .
FROM python:3.11-slim
WORKDIR /app
COPY outreach/requirements.txt outreach/requirements.txt
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# Chromium runs headed on a virtual screen (xvfb). x11vnc + noVNC are only used by login.sh.
# libatomic1 first: Playwright's bundled node needs it before `playwright install` can run.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 xauth xvfb x11vnc novnc websockify \
 && pip install --no-cache-dir -r outreach/requirements.txt \
 && sed -i 's/is_blocking_reel: bool$/is_blocking_reel: Optional[bool] = None/; s/is_muting_reel: bool$/is_muting_reel: Optional[bool] = None/' \
      /usr/local/lib/python3.11/site-packages/instagrapi/types.py \
 && playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*
COPY tools/sync_notion_followups.py tools/notion_warm_review.json tools/
COPY outreach/*.py outreach/config.toml outreach/login.sh outreach/
COPY sourcing/*.py sourcing/config.toml sourcing/
ARG UID=1000
ARG GID=1000
RUN groupadd -g ${GID} outreach && useradd -u ${UID} -g ${GID} -m outreach
USER outreach
CMD ["python", "-m", "outreach.run", "status"]
