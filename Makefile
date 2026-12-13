PYTHON ?= python3
MONERO_BIN ?= $(XZPRV_MONERO_BIN)

.PHONY: test checks acceptance live-xmr ui capture-ui

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

checks:
	$(PYTHON) -m xzprv checks

acceptance:
	$(PYTHON) -m xzprv acceptance

# Native XMR recovery against a throwaway local testnet chain, spend included.
# Needs the official Monero binaries: set XZPRV_MONERO_BIN to their directory.
live-xmr:
	$(PYTHON) -m xzprv live-xmr --monero-bin "$(MONERO_BIN)" --blocks 70

ui:
	$(PYTHON) -m xzprv ui

# Photograph the console from the X server. Needs Xvfb, xwd and Pillow.
capture-ui:
	bash scripts/capture_ui.sh /tmp/xzprv-ui
