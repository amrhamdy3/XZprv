// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

public class CompositeTest {

    private static byte[] repeat(int value, int length) {
        byte[] out = new byte[length];
        java.util.Arrays.fill(out, (byte) value);
        return out;
    }

    @Test
    public void aKemPublicKeyRoundTripsAtTheLengthTheFormatFixes() throws Exception {
        KemPublicKey key = new KemPublicKey(repeat(0x11, 32), repeat(0x22, 1184));
        byte[] encoded = key.encoded();
        assertEquals(1230, encoded.length);
        assertEquals(0x01, encoded[0] & 0xff);
        assertEquals(0x01, encoded[1] & 0xff);
        KemPublicKey decoded = Composite.decodeKemPublic(encoded);
        assertArrayEquals(key.classical(), decoded.classical());
        assertArrayEquals(key.postQuantum(), decoded.postQuantum());
    }

    @Test
    public void aKemCiphertextRoundTripsAtTheLengthTheFormatFixes() throws Exception {
        KemCiphertext value = new KemCiphertext(repeat(0x33, 32), repeat(0x44, 1088));
        byte[] encoded = value.encoded();
        assertEquals(1134, encoded.length);
        assertArrayEquals(value.postQuantum(), Composite.decodeKemCiphertext(encoded).postQuantum());
    }

    @Test
    public void theVersionAndTypeBytesAreChecked() throws Exception {
        byte[] encoded = new KemPublicKey(repeat(1, 32), repeat(2, 1184)).encoded();

        byte[] badVersion = encoded.clone();
        badVersion[0] = 0x02;
        expectRefusal(badVersion, "unknown encoding version");

        byte[] wrongType = encoded.clone();
        wrongType[1] = 0x02;
        expectRefusal(wrongType, "expected a KEM public key");

        byte[] ciphertextAsPublic = new KemCiphertext(repeat(1, 32), repeat(2, 1088)).encoded();
        expectRefusal(ciphertextAsPublic, "expected a KEM public key");
    }

    @Test
    public void aRelabelledAlgorithmIsRefused() throws Exception {
        byte[] encoded = new KemPublicKey(repeat(1, 32), repeat(2, 1184)).encoded();
        // The second component's algorithm identifier, relabelled from ML-KEM to
        // X25519: a parser that accepted any pair would let a weak half be
        // presented as a strong one.
        int offset = 2 + 6 + 32;
        encoded[offset] = 0x00;
        encoded[offset + 1] = 0x01;
        expectRefusal(encoded, "component expects algorithm 0x0002");
    }

    @Test
    public void aWrongComponentLengthIsRefused() throws Exception {
        byte[] encoded = new KemPublicKey(repeat(1, 32), repeat(2, 1184)).encoded();
        // The second component's 4-byte length field, moved from 1184 to 928.
        int lengthField = 2 + 6 + 32 + 2;
        byte[] shorter = encoded.clone();
        shorter[lengthField + 2] = 0x03;
        shorter[lengthField + 3] = (byte) 0xa0;
        expectRefusal(shorter, "must be 1184 bytes, got 928");
    }

    @Test
    public void truncatedAndTrailingBytesAreRefused() throws Exception {
        byte[] encoded = new KemPublicKey(repeat(1, 32), repeat(2, 1184)).encoded();
        expectRefusal(Bytes.copy(encoded, 0, encoded.length - 1), "truncated");
        expectRefusal(Bytes.copy(encoded, 0, 3), "truncated component header");
        expectRefusal(Bytes.concat(encoded, new byte[] {0}), "trailing bytes");
        expectRefusal(new byte[] {1}, "too short");
    }

    private static void expectRefusal(byte[] data, String message) {
        try {
            Composite.decodeKemPublic(data);
            fail("accepted: " + Bytes.hex(data));
        } catch (VaultException expected) {
            assertTrue(
                    "message was: " + expected.getMessage(),
                    expected.getMessage().contains(message));
        }
    }
}
