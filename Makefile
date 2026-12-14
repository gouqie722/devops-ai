.DEFAULT_GOAL := dev

HOST ?= 127.0.0.1
PORT ?= 8000
ADMIN_USERNAME ?= admin

ifeq ($(OS),Windows_NT)
BACKEND_PYTHON ?= .venv/Scripts/python.exe
else
BACKEND_PYTHON ?= .venv/bin/python
endif

.PHONY: dev migrate admin

dev:
	cd backend && "$(BACKEND_PYTHON)" -m uvicorn app.main:app --host "$(HOST)" --port "$(PORT)" --reload

migrate:
	cd backend && "$(BACKEND_PYTHON)" -m alembic upgrade head

admin:
	cd backend && "$(BACKEND_PYTHON)" -m app.cli create-admin --username "$(ADMIN_USERNAME)"
