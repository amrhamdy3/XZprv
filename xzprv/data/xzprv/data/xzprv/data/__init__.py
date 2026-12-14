# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Data files that ship inside the installed package.

The acceptance harness needs its fixtures at run time, and an installed wheel
has no source checkout, so the fixtures travel with the package. They are read
through :func:`xzprv.fixtures.shipped_fixtures_dir`, never by a relative path.
"""
