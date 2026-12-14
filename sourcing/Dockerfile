# Build from the repository root:  docker build -f sourcing/Dockerfile -t unlxck-sourcing:1.0 .
# Standard library only: no pip packages, no browser. Reuses the outreach Notion helper read-only.
FROM python:3.11-slim
WORKDIR /app
COPY tools/sync_notion_followups.py tools/notion_warm_review.json tools/
COPY outreach/__init__.py outreach/notion.py outreach/
COPY sourcing/*.py sourcing/config.toml sourcing/
ARG UID=1000
ARG GID=1000
RUN groupadd -g ${GID} sourcing && useradd -u ${UID} -g ${GID} -m sourcing
USER sourcing
ENTRYPOINT ["python", "-m", "sourcing.run"]
CMD ["status"]
