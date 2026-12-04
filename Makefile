# ═══════════════════════════════════════════════════════════════
# 统一命令入口
#
#   make            列出所有命令
#   make doctor     环境自检
#   make test       快速测试（不含集成）
#
# 注意：本文件缩进必须用 Tab，不能用空格。
# ═══════════════════════════════════════════════════════════════

SHELL := /usr/bin/sh
.DEFAULT_GOAL := help

.PHONY: help doctor setup lint format test test-contract test-integration test-all cov check migrate up down logs ps clean

help:  ## 列出所有可用命令
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

doctor:  ## 检查本机环境是否就绪
	@echo "== environment self-check =="
	@python -c "import sys; print('python     :', sys.executable)"
	@python -c "import sys; print('venv       :', 'OK' if sys.base_prefix != sys.prefix else 'NO (venv not activated)')"
	@python -m ruff --version 2>/dev/null || echo "ruff       : MISSING"
	@python -m mypy --version 2>/dev/null || echo "mypy       : MISSING"
	@python -m pytest --version 2>/dev/null || echo "pytest     : MISSING"
	@pre-commit --version 2>/dev/null || echo "pre-commit : MISSING"
	@docker --version 2>/dev/null || echo "docker     : MISSING (not needed for local dev)"

setup:  ## 初始化开发环境（装依赖 + 装钩子）
	python -m pip install --upgrade pip
	pip install -r backend/requirements-dev.txt
	pre-commit install
	@echo "Setup complete. Next: cp backend/.env.example backend/.env"

lint:  ## 静态检查（ruff + oxlint）
	cd backend && python -m ruff check .
	cd frontend && npm run lint

format:  ## 自动格式化
	cd backend && python -m ruff format .
	cd backend && python -m ruff check . --fix

test:  ## 快速测试（unit + contract，无需任何外部依赖）
	cd backend && python -m pytest -q --no-cov -m "unit or contract"

test-contract:  ## 只跑契约测试（真实 ASGI 栈，依赖用替身）
	cd backend && python -m pytest -q --no-cov -m contract

test-integration:  ## 只跑集成测试（需要真实 MySQL/PG/Redis）
	cd backend && python -m pytest -q -m integration

test-all:  ## 全量测试（含集成；eval 默认跳过）
	cd backend && python -m pytest -q

cov:  ## 覆盖率检查（低于门禁直接失败）
	cd backend && python -m pytest --cov=app

# 注意：pytest 那行与 test 目标保持一致，改一处需同步另一处
check:  ## 提交前自检（前后端 lint + 快测 + 配置契约）
	cd backend && python -m ruff check .
	cd frontend && npm run lint
	cd backend && python -m pytest -q --no-cov -m "unit or contract"
	cd backend && python scripts/dev/check_env_example.py

migrate:  ## 双库迁移到最新版本
	cd backend && python -m alembic upgrade head
	cd backend && python -m alembic -n postgres upgrade head

up:  ## 启动全栈
	docker compose up -d --build
	@docker compose ps

down:  ## 停止全栈
	docker compose down

logs:  ## 跟踪后端日志
	docker compose logs -f backend

ps:  ## 查看容器状态
	docker compose ps

clean:  ## 清理构建与缓存产物
	find . -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
	rm -rf backend/.pytest_cache backend/.ruff_cache backend/.mypy_cache backend/.coverage
	@echo "Caches cleaned."
