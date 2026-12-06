.PHONY: demo test lint eval web http docs
demo:
	uv run semlayer demo
test:
	uv run pytest -q
lint:
	uv run ruff check src tests scripts eval examples
eval:
	uv run semlayer eval --oracle
web:
	uv run semlayer serve --web
http:
	uv run semlayer serve --transport http --port 8000
docs:
	uv run --group docs mkdocs serve
