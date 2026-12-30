# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183

# One image for each command of the ski planner. The code needs the standard
# library of Python only, so there is nothing to install.

# Base image pinned by tag and digest (Debian 13 "trixie", Python 3.13).
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ARG VERSION=0
RUN groupadd --gid 10001 app \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin app \
 && install -d -o 10001 -g 10001 /results

# Code only, owned by root and read-only for the app user.
COPY ski_planner/ /app/ski_planner/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app \
    HOME=/tmp \
    APP_VERSION=${VERSION}

WORKDIR /app
USER 10001:10001
ENTRYPOINT ["python3", "-m", "ski_planner"]
CMD ["--help"]
