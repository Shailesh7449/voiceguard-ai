.PHONY: install run run-backend run-frontend test test-unit benchmark build docker-up docker-down clean

UV ?= uv
PYTHON ?= .venv/Scripts/python.exe

install:
	$(UV) sync
	cd frontend && npm install

run-backend:
	PYTHONPATH=backend $(UV) run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

run-frontend:
	cd frontend && npm run dev

run:
	@echo "Start backend in terminal 1: make run-backend"
	@echo "Start frontend in terminal 2: make run-frontend"
	@echo "Or run full stack via Docker: make docker-up"

test:
	$(UV) run pytest -v -rs --tb=short

test-unit:
	$(UV) run pytest tests/unit tests/invariants tests/adversarial -v --tb=short

benchmark:
	$(UV) run python benchmarks/run_benchmarks.py

build:
	cd frontend && npm run build

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

clean:
	rm -rf .pytest_cache frontend/dist
