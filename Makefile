# Makefile for this Django project.
#
# Usage:
#   make install   -> create the virtual environment (if missing) and install requirements.txt
#   make activate  -> print the command that activates the virtual environment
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

.PHONY: install activate

# Creates the venv the first time it is needed. Make only runs this rule when
# $(VENV)/bin/activate does not exist yet, so repeat runs skip it.
$(VENV)/bin/activate:
	$(PYTHON) -m venv $(VENV)

# install: make sure the venv exists, upgrade pip, then install the pinned
# packages from requirements.txt into the venv.
install: $(VENV)/bin/activate
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

# activate: Make runs every command in a child shell, so it cannot activate the
# venv in the terminal you typed "make" in. This target prints the command
# instead; run it yourself, or use: eval "$$(make -s activate)"
# Leave the venv later with: deactivate
activate: $(VENV)/bin/activate
	@echo "source $(VENV)/bin/activate"
