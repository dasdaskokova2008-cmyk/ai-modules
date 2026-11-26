PY := backend/.venv/bin/python
# Host port of the app (8000 is often taken by other projects); override: make dev-backend PORT=9000
PORT ?= 8010
.PHONY: setup dev-backend dev-frontend build test typecheck examples benchmark docs docker-build docker-up docker-down

setup:            ## Установить зависимости бэкенда и фронтенда
	python3 -m venv backend/.venv && $(PY) -m pip install -r backend/requirements-dev.txt
	cd frontend && npm ci

dev-backend:      ## API и интерфейс на http://127.0.0.1:$(PORT) с автоперезагрузкой
	cd backend && .venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port $(PORT)

dev-frontend:     ## Интерфейс на http://127.0.0.1:5173 (проксирует /api на :$(PORT))
	cd frontend && API_URL=http://127.0.0.1:$(PORT) npm run dev

build:            ## Собрать фронтенд (FastAPI будет раздавать frontend/dist)
	cd frontend && npm run build

test:             ## Тесты бэкенда
	cd backend && .venv/bin/python -m pytest -q

typecheck:        ## Проверка типов фронтенда
	cd frontend && npx tsc -b --noEmit

examples:         ## Пересоздать примеры задач и схем
	$(PY) scripts/build_examples.py

benchmark:        ## Сравнительный прогон движков (нужен интернет для ИИ)
	cd backend && .venv/bin/python ../scripts/benchmark.py

docs:             ## Сгенерировать справочник модулей и правил
	cd backend && .venv/bin/python ../scripts/gen_docs.py

docker-build:
	docker compose build

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down
