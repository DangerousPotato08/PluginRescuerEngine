.PHONY: check test lint smoke

lint:
	python -m ruff check .

test:
	python -m pytest -q

smoke:
	python -m plugins_rescuer.cli.main --platform spigot --from 1.12.2 --to 26.1.2 ./example-plugin

check: lint test smoke
