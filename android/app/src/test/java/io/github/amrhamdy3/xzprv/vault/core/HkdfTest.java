// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

public class HkdfTest {

    /** RFC 5869, appendix A.1: the one published vector this format's KDF must reproduce. */
    @Test
    public void rfc5869TestCaseOne() throws Exception {
        byte[] ikm = new byte[22];
        java.util.Arrays.fill(ikm, (byte) 0x0b);
        byte[] salt = Bytes.unhex("000102030405060708090a0b0c");
        byte[] info = Bytes.unhex("f0f1f2f3f4f5f6f7f8f9");
        byte[] okm = Hkdf.derive(ikm, salt, info, 42);
        assertEquals(
                "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
                        + "34007208d5b887185865",
                Bytes.hex(okm));
    }

    /** RFC 5869 section 2.2: an absent salt is the 32 zero bytes, and so is an empty key. */
    @Test
    public void anEmptySaltIsTheSameAsThirtyTwoZeroBytes() throws Exception {
        byte[] ikm = Bytes.unhex("0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b0b");
        byte[] info = "xzprv-pq-vault-v1".getBytes("US-ASCII");
        assertEquals(
                Bytes.hex(Hkdf.derive(ikm, new byte[0], info, 32)),
                Bytes.hex(Hkdf.derive(ikm, new byte[32], info, 32)));
    }

    @Test
    public void theInfoStringChangesTheKey() throws Exception {
        byte[] ikm = new byte[32];
        byte[] one = Hkdf.derive(ikm, new byte[0], new byte[] {1, 1, 1}, 32);
        byte[] two = Hkdf.derive(ikm, new byte[0], new byte[] {1, 2, 1}, 32);
        assertTrue(!java.util.Arrays.equals(one, two));
    }

    @Test
    public void anOutOfRangeLengthIsRefused() throws Exception {
        try {
            Hkdf.derive(new byte[32], new byte[0], new byte[0], 0);
            fail("a zero-length HKDF output was accepted");
        } catch (VaultException expected) {
            assertTrue(expected.getMessage().contains("out of range"));
        }
    }
}
