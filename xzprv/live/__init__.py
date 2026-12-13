# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The live side of the harness: things that start real engines.

Only the modules in this package start processes. Everything outside it stays
offline by default, so the unit suite never needs a wallet engine.
"""
