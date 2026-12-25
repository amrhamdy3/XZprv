PYTHON ?= python3
MONERO_BIN ?= $(XZPRV_MONERO_BIN)

.PHONY: test security checks acceptance live-xmr live-ringct live-subaddress ui capture-ui

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

# The security gate: the secret scan, the engine boundary, the loopback-only
# rule and the fail-closed tests, then the whole suite. See docs/threat-model.md.
security:
	$(PYTHON) -m unittest tests.test_security_boundaries -v
	$(PYTHON) -m unittest tests.test_no_network_or_secrets -v
	$(PYTHON) -m unittest discover -s tests -t .

checks:
	$(PYTHON) -m xzprv checks

acceptance:
	$(PYTHON) -m xzprv acceptance

# Native XMR recovery against a throwaway local testnet chain, spend included.
# Needs the official Monero binaries: set XZPRV_MONERO_BIN to their directory.
live-xmr:
	$(PYTHON) -m xzprv live-xmr --monero-bin "$(MONERO_BIN)" --blocks 70

# The same recovery check with RingCT active (hidden amounts). Needs the
# v0.18.5.5 wallet, see docs/status.md.
live-ringct:
	$(PYTHON) -m xzprv live-ringct --monero-bin "$(MONERO_BIN)"

live-subaddress:
	$(PYTHON) -m xzprv live-subaddress --monero-bin "$(MONERO_BIN)"

ui:
	$(PYTHON) -m xzprv ui

# Photograph the console from the X server. Needs Xvfb, xwd and Pillow.
capture-ui:
	bash scripts/capture_ui.sh /tmp/xzprv-ui
