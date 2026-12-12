.DEFAULT_GOAL := help
.NOTPARALLEL:
.PHONY: help setup apply update secrets backup restore recover hermes status logs ssh desktop workspace workspace-off monitor
help:
	@echo 'setup  apply  update  secrets  backup  restore  recover  hermes  status  logs  ssh  desktop  workspace  workspace-off  monitor'

# `make recover IP` is `make recover HOST=IP`.
ifeq (recover,$(firstword $(MAKECMDGOALS)))
ifneq (,$(word 2,$(MAKECMDGOALS)))
export HOST := $(word 2,$(MAKECMDGOALS))
$(eval $(HOST):;@:)
endif
endif

# Export literal values, including text that looks like a shell or Make expression.
params := HOST HOSTKEY TARGET BACKUP ARGS ACTIVATE FENCED REPLACE_DATA STOP FOLLOW SERVICE AGE_KEY
$(foreach p,$(params),$(eval override export $(p) := $$(value $(p))))
ifeq ($(origin USER),command line)
override export BOOT_USER := $(value USER)
endif

# Any Python 3.12+ works; Homebrew, when present, installs what is missing.
PYTHON := $(firstword $(foreach p,python3.15 python3.14 python3.13 python3.12 python3,$(shell command -v $(p) 2>/dev/null)))

setup:
	@if command -v brew >/dev/null; then for formula in python@3.15 age awscli; do brew list --versions $$formula >/dev/null || brew install $$formula || exit 1; done; fi
	@missing=; for tool in git ssh ssh-keyscan age age-keygen aws tailscale; do command -v $$tool >/dev/null || missing="$$missing $$tool"; done; \
	if [ -n "$$missing" ]; then echo "Instale:$$missing (age 1.4+: github.com/FiloSottile/age/releases; Tailscale: tailscale.com/download)"; exit 1; fi
	@"$(PYTHON)" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null || { echo 'Requer Python 3.12 ou mais recente'; exit 1; }
	@"$(PYTHON)" -m venv .venv
	@.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
	@.venv/bin/python host/control.py setup

apply update secrets backup restore recover hermes status logs ssh desktop workspace workspace-off monitor:
	@.venv/bin/python host/control.py $@
