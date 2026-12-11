# syntax=docker/dockerfile:1

# Test image: the project's Python and ffmpeg in one place, so the lint and the
# test suite run the same way in CI and on any machine with Docker.
# Not a production image: it installs the development tools and runs no server.
#
#   make docker-test                      build it and run the tests with coverage
#   docker run --rm discovery-tests make lint VENV=/opt/venv
#   docker run --rm discovery-tests make typecheck VENV=/opt/venv

# Pinned to Debian 13 (trixie) as well as Python 3.13, so a new Debian release
# can't silently change the ffmpeg version underneath the tests.
FROM python:3.13-slim-trixie

# PYTHONDONTWRITEBYTECODE: no __pycache__ folders in a throwaway container.
# PYTHONUNBUFFERED: test output appears as it happens, not when a buffer fills.
# PIP_*: no download cache in the image, and no "new pip available" notices.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# ffmpeg (with its MP3 encoder) for the app and the tests; make to run the same
# Makefile targets as local development. One layer, with apt's package lists
# removed afterwards so they don't stay in the image.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg make \
    && rm -rf /var/lib/apt/lists/*

# A virtual environment outside the project folder, at the path the Makefile is
# pointed to with VENV=/opt/venv.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Requirements first, on their own: Docker reuses this layer (and skips the
# install) until a requirements file changes, however much the code changes.
COPY requirements.txt requirements-dev.txt /tmp/
RUN pip install -r /tmp/requirements-dev.txt

# Run as an ordinary user, not root, as the app would in production.
# /app is created owned by tester: WORKDIR would create it owned by root, and
# COPY --chown only changes the copied files, not the folder. tester has to be
# able to create files there: Ruff's cache, .coverage and coverage.xml.
RUN useradd --create-home tester \
    && install --directory --owner=tester --group=tester /app
WORKDIR /app
COPY --chown=tester:tester . .
# The Makefile reinstalls the dev tools when requirements-dev.txt is newer than
# ruff. They were installed above, so mark ruff as newer than the copied file;
# otherwise make would try to pip install as tester, who can't write /opt/venv.
RUN touch /opt/venv/bin/ruff
USER tester

# The default command: every test, under coverage, writing /app/coverage.xml.
CMD ["make", "coverage", "VENV=/opt/venv"]
