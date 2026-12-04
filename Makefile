.DEFAULT_GOAL := help
.NOTPARALLEL:
.PHONY: help setup apply secrets backup restore hermes status logs ssh desktop acesso workspace
help:
	@echo 'setup  apply  secrets  backup  restore  hermes  status  logs  ssh  desktop  acesso  workspace'

# Export literal values, including text that looks like a shell or Make expression.
params := SOURCE HOST TARGET RESTORE BACKUP ARGS ACTIVATE FENCED REPLACE_ID REPLACE_DATA DRAIN_ID FOLLOW SERVICE SSH_KEY AGE_KEY
$(foreach p,$(params),$(eval override export $(p) := $$(value $(p))))
ifeq ($(origin USER),command line)
override export BOOT_USER := $(value USER)
endif

setup:
	@command -v brew >/dev/null || { echo 'Instale Homebrew no Mac'; exit 1; }
	@for tool in git make ssh; do command -v $$tool >/dev/null || exit 1; done
	@for formula in python@3.15 age awscli; do brew list --versions $$formula >/dev/null || brew install $$formula || exit 1; done
	@command -v tailscale >/dev/null || { echo 'Instale o Tailscale e autentique o Mac na tailnet'; exit 1; }
	@"$$(brew --prefix python@3.15)/bin/python3.15" -m venv .venv
	@.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
	@tailscale status --json | .venv/bin/python -c 'import json,sys; sys.exit(json.load(sys.stdin)["BackendState"] != "Running")'

apply secrets backup restore hermes status logs ssh desktop:
	@.venv/bin/python host/control.py $@

acesso:
	@.venv/bin/python host/approval.py install

workspace: acesso
	@.venv/bin/python host/workspace.py
