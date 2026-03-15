# Mobile SaaS Builder — Makefile
.PHONY: install check build

install:
	chmod +x install.sh && ./install.sh

venv:
	python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt

check:
	source .venv/bin/activate && python builder/main.py check

build:
	source .venv/bin/activate && python builder/main.py build \
		--prompt "$(PROMPT)" \
		--app-name "$(APP_NAME)"

list:
	source .venv/bin/activate && python builder/main.py list
