# Build from the repository root:  docker build -f outreach/Dockerfile -t unlxck-outreach:1.0 .
FROM python:3.11-slim
WORKDIR /app
COPY outreach/requirements.txt outreach/requirements.txt
RUN pip install --no-cache-dir -r outreach/requirements.txt
# Same instagrapi model fix as the existing unlxck-instagram image.
RUN sed -i 's/is_blocking_reel: bool$/is_blocking_reel: Optional[bool] = None/; s/is_muting_reel: bool$/is_muting_reel: Optional[bool] = None/' /usr/local/lib/python3.11/site-packages/instagrapi/types.py
COPY tools/sync_notion_followups.py tools/notion_warm_review.json tools/
COPY outreach/*.py outreach/config.toml outreach/
ARG UID=1000
ARG GID=1000
RUN groupadd -g ${GID} outreach && useradd -u ${UID} -g ${GID} -M outreach
USER outreach
CMD ["python", "-m", "outreach.run", "status"]
