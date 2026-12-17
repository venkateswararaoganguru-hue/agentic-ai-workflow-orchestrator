.PHONY: install test demo run docker clean

install:
	pip install -r requirements.txt
	pip install pytest httpx

test:
	python -m pytest -q

demo:
	python -m app.cli

run:
	uvicorn app.main:app --reload

docker:
	docker build -t agentic-ai-workflow-orchestrator .
	docker run --rm -p 8000:8000 agentic-ai-workflow-orchestrator

clean:
	rm -rf .pytest_cache **/__pycache__
