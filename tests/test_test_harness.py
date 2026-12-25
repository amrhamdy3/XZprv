# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The test files themselves have to be runnable one at a time.

Three of them carried their ``if __name__ == "__main__"`` block in the middle of
the file, so ``python3 tests/test_exposure.py`` ran the classes above it and
silently skipped the rest - including the auth-over-HTTP tests in
tests/test_walletd.py. Discovery ran everything, so CI stayed green and nothing
told anyone the hand-run was partial.
"""

import ast
import unittest
from pathlib import Path

TESTS = Path(__file__).parent


def _main_block_index(tree: ast.Module) -> int | None:
    for index, node in enumerate(tree.body):
        if isinstance(node, ast.If) and "__name__" in ast.unparse(node.test):
            return index
    return None


class MainBlockPositionTests(unittest.TestCase):
    def test_every_main_block_is_the_last_statement_in_its_file(self):
        offenders = []
        for path in sorted(TESTS.glob("test_*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            index = _main_block_index(tree)
            if index is not None and index != len(tree.body) - 1:
                offenders.append(f"{path.name}:{tree.body[index].lineno}")
        self.assertEqual(
            offenders,
            [],
            "these files stop running tests at the main block and skip the classes below it: "
            + ", ".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()
