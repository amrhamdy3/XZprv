# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""XZprv Wallet - application layer scaffold.

This package holds the parts of the wallet that are safe to write in Python:
configuration, node lists, language and UI logic, and the recovery acceptance
harness. It contains no cryptography. Key derivation, address derivation,
chain scanning and signing belong to a native wallet engine behind
``xzprv.engines.base.WalletEngine``.
"""

__version__ = "0.4.2"
