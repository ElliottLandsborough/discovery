# Makefile for this Django project.
#
# Usage:
#   make install   -> create the virtual environment (if missing) and install requirements.txt
#   make lint      -> check code style and common mistakes with Ruff; changes nothing
#   make format    -> fix what Ruff can fix automatically and reformat the code
#   make upload    -> pick an audio file in a dialog and upload it as the admin user
#                     (or skip the dialog: make upload FILE=path/to/song.mp3)
#
# Why a virtual environment?
#   A venv is a project-local copy of Python with its own site-packages folder.
#   Installing into it keeps this project's Django/DRF versions separate from the
#   system/Homebrew Python and from other projects. To rebuild it from scratch,
#   delete the .venv folder and run make install again. .venv/ is already in .gitignore.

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

.PHONY: install lint format upload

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

# lint: report problems without changing any files, and fail if there are any.
# This is the command a CI job or pre-commit hook would run.
#   ruff check           -> rule violations (unused imports, import order, likely bugs)
#   ruff format --check  -> files whose formatting differs from what ruff format would write
lint: $(RUFF)
	$(RUFF) check .
	$(RUFF) format --check .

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
