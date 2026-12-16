# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The caller: one function, unchanged, over two unrelated stub schemes.

Folded in from the old xzprv/signing.py when the two seams became one module.
The registry in xzprv/crypto says which scheme a network verifies; this holds the
caller's contract: the same call over two different schemes, and a report that
names whichever scheme it was handed.
"""

import hashlib
import hmac
import unittest

from xzprv.crypto import Authorised, SchemeError, authorise


class MacStub:
    """A test double: HMAC-SHA256 wearing the interface. Not a signature scheme.

    The verifying key is the signing key, so anyone who can check a signature can
    make one. It exists to exercise the caller, nothing else.
    """

    def __init__(self, scheme_id: str = "mac-stub", size: int = 32) -> None:
        if size < 1:
            raise ValueError("a stub signature is at least one byte")
        self.scheme_id = scheme_id
        self.name = f"HMAC-SHA256 test double ({scheme_id})"
        self.signature_bytes = size
        self._size = size

    def sign(self, message: bytes, secret_key: bytes) -> bytes:
        return hmac.new(bytes(secret_key), bytes(message), hashlib.sha256).digest()[: self._size]

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        return hmac.compare_digest(self.sign(message, public_key), bytes(signature))


class TruncatedStub(MacStub):
    """A second double, with another identifier and another signature size."""

    def __init__(self) -> None:
        super().__init__(scheme_id="truncated-stub", size=16)


class CallerTests(unittest.TestCase):
    def test_the_caller_does_not_care_which_scheme_is_behind_the_interface(self) -> None:
        message = b"a spend to authorise"
        secret = b"a throwaway secret"
        for scheme in (MacStub(), TruncatedStub()):
            with self.subTest(scheme=scheme.scheme_id):
                result = authorise(scheme, message, secret, secret)
                self.assertIsInstance(result, Authorised)
                self.assertEqual(result.scheme_id, scheme.scheme_id)
                self.assertEqual(result.message_bytes, len(message))
                self.assertEqual(len(result.signature), scheme.signature_bytes)
                self.assertTrue(scheme.verify(message, result.signature, secret))

    def test_the_report_names_the_scheme_that_signed(self) -> None:
        message = b"x"
        first = authorise(MacStub(), message, b"k", b"k")
        second = authorise(TruncatedStub(), message, b"k", b"k")
        self.assertNotEqual(first.scheme_id, second.scheme_id)
        self.assertEqual(first.as_dict()["scheme_id"], "mac-stub")
        self.assertEqual(second.as_dict()["signature_bytes"], 16)

    def test_an_object_without_the_interface_is_refused(self) -> None:
        with self.assertRaises(SchemeError):
            authorise(object(), b"x", b"k", b"k")

    def test_a_signature_that_does_not_verify_is_refused(self) -> None:
        class Lying(MacStub):
            def verify(self, message, signature, public_key):
                return False

        with self.assertRaises(SchemeError):
            authorise(Lying(), b"x", b"k", b"k")


if __name__ == "__main__":
    unittest.main()
