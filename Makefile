.PHONY: help dev prod down logs migrate seed test clean

# Цвета для вывода
GREEN  := \033[0;32m
YELLOW := \033[1;33m
NC     := \033[0m

help: ## Показать справку
	@echo "$(GREEN)МилаТех МИС — Управление проектом$(NC)"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "$(YELLOW)%-15s$(NC) %s\n", $$1, $$2}'

# === Разработка ===

dev: ## Запустить в режиме разработки
	@echo "$(GREEN)🚀 Запуск в режиме разработки...$(NC)"
	docker compose --profile dev up -d --build
	@echo "$(GREEN)✅ Frontend: http://localhost:3000$(NC)"
	@echo "$(GREEN)✅ Backend API: http://localhost:8000$(NC)"
	@echo "$(GREEN)✅ Swagger UI: http://localhost:8000/docs$(NC)"
	@echo "$(GREEN)✅ MinIO Console: http://localhost:9001$(NC)"

dev-down: ## Остановить dev-окружение
	docker compose --profile dev down

# === Продакшен ===

prod: ## Запустить в продакшен-режиме
	@echo "$(GREEN)🚀 Запуск в продакшен-режиме...$(NC)"
	docker compose --profile prod up -d --build
	@echo "$(GREEN)✅ Приложение: http://localhost$(NC)"

prod-down: ## Остановить prod-окружение
	docker compose --profile prod down

# === База данных ===

migrate: ## Применить миграции БД
	docker compose exec backend alembic upgrade head

migrate-create: ## Создать новую миграцию (usage: make migrate-create MSG="add users")
	docker compose exec backend alembic revision --autogenerate -m "$(MSG)"

seed: ## Запустить сидирование данных
	docker compose exec backend python -m app.db.seed_runner

db-shell: ## Подключиться к PostgreSQL
	docker compose exec postgres psql -U mila -d mila_mis

# === Логи ===

logs: ## Показать логи всех сервисов
	docker compose logs -f

logs-backend: ## Логи backend
	docker compose logs -f backend

logs-frontend: ## Логи frontend
	docker compose logs -f frontend

# === Тестирование ===

test: ## Запустить тесты
	docker compose exec backend pytest

test-cov: ## Тесты с покрытием
	docker compose exec backend pytest --cov=app --cov-report=html

# === Обслуживание ===

clean: ## Очистить все данные (ВНИМАНИЕ: удалит БД!)
	@echo "$(YELLOW)⚠️  Это удалит все данные!$(NC)"
	@read -p "Продолжить? [y/N] " response && [ "$$response" = "y" ] || exit 1
	docker compose down -v
	@echo "$(GREEN)✅ Очищено$(NC)"

restart: ## Перезапустить все сервисы
	docker compose restart

status: ## Показать статус всех контейнеров
	docker compose ps

# === Утилиты ===

shell-backend: ## Bash в контейнере backend
	docker compose exec backend bash

shell-frontend: ## Shell в контейнере frontend
	docker compose exec frontend sh

generate-secret: ## Сгенерировать секретный ключ
	@python3 -c "import secrets; print(secrets.token_urlsafe(64))"