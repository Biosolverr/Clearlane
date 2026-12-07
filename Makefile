# Common tasks. GENVM_VERSION pins the SDK that direct mode downloads (needs GitHub access on first run).
export GENVM_VERSION ?= v0.6.0-rc17

.PHONY: install lint docs docs-check test test-integration mutation check

install:
	pip install -r requirements-dev.txt

lint:                ## AST lint + SDK validation + schema, as for GenVM v0.4
	genvm-lint check contracts/clearlane.py

docs:                ## regenerate docs/API.md and docs/POLICY.md from the contract
	python scripts/gen_docs.py

docs-check:
	python scripts/gen_docs.py --check

test:                ## direct-mode suite (no node needed)
	pytest tests/direct -q

test-integration:    ## gltest suite against a running Studio / localnet (see docs/TESTING.md)
	gltest tests/integration -v -s

mutation:            ## slow (~10 min): break the contract on purpose, the tests must notice
	python scripts/mutation_check.py

check: lint docs-check test
