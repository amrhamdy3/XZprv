PYTHON ?= python3
MONERO_BIN ?= $(XZPRV_MONERO_BIN)

.PHONY: test acceptance live-xmr ui

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

acceptance:
	$(PYTHON) -m xzprv.acceptance --fixtures tests/fixtures

# Native XMR recovery against a throwaway local testnet chain.
# Needs the official Monero binaries: set XZPRV_MONERO_BIN to their directory.
live-xmr:
	$(PYTHON) -m xzprv.live.xmr_testnet --monero-bin "$(MONERO_BIN)" --blocks 65

ui:
	$(PYTHON) -m xzprv.ui
