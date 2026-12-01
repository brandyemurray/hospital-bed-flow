.PHONY: install test demo serve loadtest ml mcp diagrams

install:            ## Python deps
	pip install -r requirements.txt

test:               ## idempotency, rules, validator, approval and MCP boundary tests
	python -m pytest -q

demo:               ## seed bedflow.db (3 hospitals, a day of chaotic events, ED patients, LOS predictions)
	python -m bedflow.demo

serve: demo         ## bed board + approval UI at http://localhost:8000
	uvicorn bedflow.api:app --port 8000

loadtest:           ## capacity ramp + downtime replays; writes loadtest/results.json and charts
	python -m loadtest.run

ml:                 ## local run of the length-of-stay lifecycle (mirrors ml/bqml/*.sql)
	python -m ml.validate_local

mcp:                ## placement tools over MCP (stdio)
	python -m agent.mcp_server

diagrams:           ## re-render the container diagram
	dot -Tpng -Gdpi=150 docs/c4/containers.dot -o docs/c4/containers.png
