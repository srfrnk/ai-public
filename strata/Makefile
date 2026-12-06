.PHONY: build run stop restart status patch-sampling

CLI ?= $(dir $(firstword $(MAKEFILE_LIST)))tools/strata_cli.py

# Everything else — image tag, CUDA arch, commit, ports, docker flags, volume
# patches — is owned by the CLI (defaults from config/strata.yaml).

build:
	$(CLI) build

run:
	$(CLI) start

stop:
	$(CLI) stop

restart:
	$(CLI) restart

status:
	$(CLI) status

patch-sampling:
	$(CLI) patch-sampling
