# Makefile for this Django project.
#
# Usage:
#   make install   -> create the virtual environment (if missing) and install requirements.txt
#   make test      -> run the test suite (needs ffmpeg installed)
#   make coverage  -> run the test suite and measure which lines it covers
#   make docker-test -> build the test image (Dockerfile) and run make coverage in it
#   make lint      -> check code style and common mistakes with Ruff; changes nothing
#   make typecheck -> check the type hints with mypy (strict); changes nothing
#   make format    -> fix what Ruff can fix automatically and reformat the code
#   make clean     -> delete everything local development creates, to start again from scratch
#   make upload    -> pick an audio file in a dialog and upload it as the admin user
#                     (or skip the dialog: make upload FILE=path/to/song.mp3)
#
# Why a virtual environment?
#   A venv is a project-local copy of Python with its own site-packages folder.
#   Installing into it keeps this project's Django/DRF versions separate from the
#   system/Homebrew Python and from other projects. To rebuild it from scratch,
#   delete the .venv folder and run make install again. .venv/ is already in .gitignore.

# Absolute path of the folder this Makefile lives in, without a trailing slash.
# Make runs recipes in whatever folder you ran make from, which isn't always this
# one (make -f path/to/Makefile ...), so clean uses this to be sure where it is.
# Must stay above any include, so the last Makefile read is this one.
PROJECT_DIR := $(patsubst %/,%,$(dir $(abspath $(lastword $(MAKEFILE_LIST)))))

# Python interpreter used to create the venv. Django 6.1 supports Python 3.12-3.14;
# 3.13 is used here. Override with: make install PYTHON=python3.12
PYTHON ?= python3.13

# Folder the virtual environment lives in.
VENV := .venv

# The venv's own pip. Calling it by path installs into the venv without
# needing the venv to be activated first.
PIP := $(VENV)/bin/pip

# Ruff, the linter and formatter. Its rules are configured in pyproject.toml.
RUFF := $(VENV)/bin/ruff

# The venv's own Python, so commands run with the project's packages.
PY := $(VENV)/bin/python

.PHONY: install test coverage docker-test lint typecheck format upload clean

# Creates the venv the first time it is needed. Make only runs this rule when
# $(VENV)/bin/activate does not exist yet, so repeat runs skip it.
$(VENV)/bin/activate:
	$(PYTHON) -m venv $(VENV)

# install: make sure the venv exists, upgrade pip, then install the pinned
# packages from requirements.txt into the venv.
install: $(VENV)/bin/activate
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

# Installs the development tools (requirements-dev.txt) the first time they are
# needed, and again whenever requirements-dev.txt changes. They're kept out of
# requirements.txt because production doesn't need them.
$(RUFF): requirements-dev.txt | $(VENV)/bin/activate
	$(PIP) install -r requirements-dev.txt
	touch $(RUFF)

# test: run every test. Depends on $(RUFF) because that rule installs
# requirements-dev.txt, which includes the app's own requirements.txt.
# The GitHub Actions workflow (.github/workflows/tests.yml) runs this too.
test: $(RUFF)
	$(PY) manage.py test

# lint: report problems without changing any files, and fail if there are any.
# This is the command a CI job or pre-commit hook would run.
#   ruff check           -> rule violations (unused imports, import order, likely bugs)
#   ruff format --check  -> files whose formatting differs from what ruff format would write
# coverage: run every test under coverage.py, print a summary, and write
# coverage.xml, the report the GitHub Actions workflow uploads to Codecov.
# What it measures is configured in pyproject.toml.
coverage: $(RUFF)
	$(PY) -m coverage run manage.py test
	$(PY) -m coverage report
	$(PY) -m coverage xml

# docker-test: the same run as CI, in the test image (needs Docker running).
# Python, ffmpeg and the packages come from the image, not this machine.
docker-test:
	docker build --tag discovery-tests .
	docker run --rm discovery-tests

lint: $(RUFF)
	$(RUFF) check .
	$(RUFF) format --check .

# typecheck: check every type hint with mypy, in strict mode, with the Django
# and DRF plugins so it understands models, querysets and serializers.
# Which files, and how strictly, is configured in pyproject.toml ([tool.mypy]).
typecheck: $(RUFF)
	$(PY) -m mypy

# format: apply Ruff's automatic fixes, then reformat. Review the diff before committing.
format: $(RUFF)
	$(RUFF) check --fix .
	$(RUFF) format .

# upload: a quick manual demo of the upload endpoint. Opens the operating
# system's file picker (macOS, Windows, or zenity/kdialog on Linux; falls back
# to tkinter, then to typing a path), uploads the file as the first superuser
# through the real API, and prints the link to the track list.
# The logic lives in tracks/management/commands/upload_track.py.
upload: $(VENV)/bin/activate
	$(PY) manage.py upload_track $(FILE)

# clean: delete everything local development creates, leaving the project as a
# fresh clone would be. Afterwards: make install, then migrate and createsuperuser.
#   db.sqlite3     the local database: every user and track (can't be undone)
#   media/         every uploaded and processed audio file
#   .venv/         the virtual environment (make install rebuilds it)
#   .ruff_cache/   Ruff's cache
#   .mypy_cache/   mypy's cache
#   .coverage, coverage.xml   coverage results
#   __pycache__/   Python's compiled files, in every folder of the project
# Each path is named explicitly, rather than `git clean -fdx`, so files git
# ignores but you want to keep (.env, personal notes) are never touched.
#
# Safety checks, in order, before anything is deleted:
#   1. cd into PROJECT_DIR, so it works on this project wherever make was run from.
#   2. Refuse unless that folder contains this project's manage.py and tracks/.
#   3. Refuse a VENV that's empty, absolute or contains "..", so a command-line
#      override like VENV=/ can't turn rm -rf into a disaster.
#   4. List what will be deleted and where, then ask. Only y or yes continues;
#      anything else, including no keyboard at all (a script), cancels.
#      FORCE=yes skips the question: make clean FORCE=yes
# The whole recipe is one shell command (the trailing backslashes), so the cd
# applies to every step, and set -e stops at the first failure.
clean:
	@set -e; \
	cd "$(PROJECT_DIR)"; \
	if [ ! -f manage.py ] || [ ! -f tracks/models.py ]; then \
		echo "Refusing to clean: $(PROJECT_DIR) doesn't look like this project."; \
		exit 1; \
	fi; \
	case "$(VENV)" in \
		""|/*|*..*) echo "Refusing to clean: VENV='$(VENV)' must be a folder inside the project."; exit 1;; \
	esac; \
	echo "make clean will permanently delete, in $(PROJECT_DIR):"; \
	for path in db.sqlite3 media "$(VENV)" .ruff_cache .mypy_cache .coverage coverage.xml; do \
		if [ -e "$$path" ]; then echo "  $$path"; fi; \
	done; \
	echo "  every __pycache__ folder"; \
	if [ "$(FORCE)" != "yes" ]; then \
		printf "Are you sure? [y/N] "; \
		answer=""; read -r answer || true; \
		case "$$answer" in \
			[yY]|[yY][eE][sS]) ;; \
			*) echo "Cancelled. Nothing was deleted."; exit 1;; \
		esac; \
	fi; \
	rm -rf db.sqlite3 media "$(VENV)" .ruff_cache .mypy_cache .coverage coverage.xml; \
	find . -type d -name __pycache__ -prune -exec rm -rf {} +; \
	echo "Done. Next: make install, then migrate and createsuperuser."
