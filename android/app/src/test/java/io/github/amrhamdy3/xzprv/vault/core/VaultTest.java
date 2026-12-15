// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

import org.junit.Before;
import org.junit.Test;

/** Every refusal the format specifies, driven the way a caller or an attacker would drive it. */
public class VaultTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    private KemKeyPair keyPair;
    private byte[] container;
    private byte[] plaintext;

    @Before
    public void setUp() throws Exception {
        keyPair = HybridKem.generate(RANDOM);
        plaintext = "a wallet file that leaves the machine".getBytes(StandardCharsets.UTF_8);
        container = Vault.seal(plaintext, keyPair.publicKey(), Vault.KIND_BACKUP, RANDOM);
    }

    @Test
    public void aContainerRoundTripsAndCarriesItsPlaintextNowhereInTheClear() throws Exception {
        assertArrayEquals(plaintext, Vault.open(container, keyPair.secretKey(), null));
        assertArrayEquals(plaintext, Vault.open(container, keyPair.secretKey(), Vault.KIND_BACKUP));
        assertEquals(plaintext.length + Vault.OVERHEAD_BYTES, container.length);

        byte[] needle = "wallet file".getBytes(StandardCharsets.UTF_8);
        assertTrue("the plaintext appears in the container", indexOf(container, needle) < 0);
    }

    @Test
    public void everyAlteredByteIsRefused() throws Exception {
        expectRefusal(flip(container, Vault.HEADER_LENGTH), "did not authenticate");
        expectRefusal(flip(container, container.length - 1), "did not authenticate");
        expectRefusal(flip(container, 2384), "did not authenticate");
        expectRefusal(flip(container, 2384 + 5), "did not authenticate");
        // An edit inside the header's encoded key material is refused when the
        // composite encoding is parsed, before any key is touched.
        expectRefusal(flip(container, 20), "not a valid composite encoding");
        // An edit inside the X25519 half of the recipient key keeps the key
        // parseable and the ML-KEM half intact, so the refusal has to come from
        // the transcript: the derived key changes and the tag fails.
        expectRefusal(flip(container, 30), "did not authenticate");
        // An edit inside the ML-KEM half is caught by the recipient check.
        expectRefusal(flip(container, 500), "sealed to a different recipient key");
    }

    @Test
    public void aRelabelledKindIsRefusedTwiceOver() throws Exception {
        byte[] relabelled = container.clone();
        relabelled[9] = Vault.KIND_WALLET;
        // The kind is in the AEAD's associated data and in the HKDF info string,
        // so this fails the tag rather than opening as a wallet.
        expectRefusal(relabelled, "did not authenticate");
    }

    @Test
    public void truncationAtEveryBoundaryIsRefused() throws Exception {
        expectRefusal(Bytes.copy(container, 0, container.length - 1), "did not authenticate");
        expectRefusal(Bytes.copy(container, 0, Vault.HEADER_LENGTH), "too short to be a container");
        expectRefusal(Bytes.copy(container, 0, Vault.HEADER_LENGTH + Vault.TAG_SIZE - 1),
                "too short to be a container");
        expectRefusal(Bytes.copy(container, 0, 100), "too short to be a container");
        expectRefusal(new byte[0], "too short to be a container");
    }

    @Test
    public void aTrailingByteIsRefused() throws Exception {
        expectRefusal(Bytes.concat(container, new byte[] {0x00}), "did not authenticate");
    }

    @Test
    public void theMagicAndEveryIdentifierAreChecked() throws Exception {
        expectRefusal(set(container, 0, (byte) 'Y'), "magic does not match");
        expectRefusal(set(container, 8, (byte) 2), "unsupported container version: 2");
        expectRefusal(set(container, 9, (byte) 3), "unknown container kind: 3");
        expectRefusal(set(container, 10, (byte) 2), "unknown key derivation identifier: 2");
        expectRefusal(set(container, 11, (byte) 2), "unknown AEAD identifier: 2");
    }

    @Test
    public void theComponentLengthsAreChecked() throws Exception {
        byte[] publicLength = container.clone();
        publicLength[12] = 0;
        publicLength[13] = 0;
        publicLength[14] = 0;
        publicLength[15] = 0;
        expectRefusal(publicLength, "the KEM public key length is 0");

        byte[] ciphertextLength = container.clone();
        ciphertextLength[1246] = 0;
        ciphertextLength[1247] = 0;
        ciphertextLength[1248] = 0;
        ciphertextLength[1249] = 0;
        expectRefusal(ciphertextLength, "the KEM ciphertext length is 0");
    }

    @Test
    public void aContainerSealedToAnotherKeyIsRefused() throws Exception {
        KemKeyPair other = HybridKem.generate(RANDOM);
        try {
            Vault.open(container, other.secretKey(), null);
            fail("a container opened with a key it was not sealed to");
        } catch (VaultException expected) {
            assertEquals(
                    "this container is sealed to a different recipient key", expected.getMessage());
        }
    }

    @Test
    public void aWalletContainerIsNotABackup() throws Exception {
        byte[] wallet = Vault.seal(plaintext, keyPair.publicKey(), Vault.KIND_WALLET, RANDOM);
        assertArrayEquals(plaintext, Vault.open(wallet, keyPair.secretKey(), Vault.KIND_WALLET));
        try {
            Vault.open(wallet, keyPair.secretKey(), Vault.KIND_BACKUP);
            fail("a wallet container opened as a backup");
        } catch (VaultException expected) {
            assertEquals("this container holds a wallet, not a backup", expected.getMessage());
        }
    }

    @Test
    public void anUnknownKindIsRefusedWhenSealing() throws Exception {
        try {
            Vault.seal(plaintext, keyPair.publicKey(), 3, RANDOM);
            fail("sealed with kind 3");
        } catch (VaultException expected) {
            assertTrue(expected.getMessage().contains("unknown container kind"));
        }
    }

    @Test
    public void aLowOrderRecipientKeyIsRefused() throws Exception {
        KemPublicKey lowOrder = new KemPublicKey(new byte[32], keyPair.publicKey().postQuantum());
        try {
            Vault.seal(plaintext, lowOrder, Vault.KIND_BACKUP, RANDOM);
            fail("sealed to an all-zero X25519 key");
        } catch (VaultException expected) {
            assertTrue(expected.getMessage().contains("low-order"));
        }
    }

    @Test
    public void theHeaderReadsWithoutAKeyAndNamesItsRecipient() throws Exception {
        Header header = Vault.parseHeader(container);
        assertEquals(Vault.VERSION, header.version());
        assertEquals(Vault.KIND_BACKUP, header.kind());
        assertEquals("backup", header.kindName());
        assertEquals(plaintext.length, header.payloadLength());
        assertEquals(keyPair.publicKey().fingerprint(), header.recipient().fingerprint());
        assertEquals(2396, header.raw().length);
        String text = String.join("\n", Vault.describe(container));
        assertTrue(text, text.contains("sealed to: " + keyPair.publicKey().fingerprint()));
        assertTrue(text, text.contains("container: " + container.length + " bytes"));
    }

    @Test
    public void twoSealsOfOneFileDifferInTheirKeyAndTheirNonce() throws Exception {
        byte[] again = Vault.seal(plaintext, keyPair.publicKey(), Vault.KIND_BACKUP, RANDOM);
        Header first = Vault.parseHeader(container);
        Header second = Vault.parseHeader(again);
        assertTrue(
                "the ephemeral halves repeat",
                !Bytes.hex(first.kemCiphertext().classical())
                        .equals(Bytes.hex(second.kemCiphertext().classical())));
        assertTrue("the nonces repeat", !Bytes.hex(first.nonce()).equals(Bytes.hex(second.nonce())));
        assertArrayEquals(plaintext, Vault.open(again, keyPair.secretKey(), null));
    }

    private static byte[] flip(byte[] data, int index) {
        byte[] copy = data.clone();
        copy[index] = (byte) (copy[index] ^ 0x01);
        return copy;
    }

    private static byte[] set(byte[] data, int index, byte value) {
        byte[] copy = data.clone();
        copy[index] = value;
        return copy;
    }

    private void expectRefusal(byte[] data, String message) {
        try {
            Vault.open(data, keyPair.secretKey(), null);
            fail("opened a container that should have been refused");
        } catch (VaultException expected) {
            assertTrue(
                    "message was: " + expected.getMessage(),
                    expected.getMessage().contains(message));
        }
    }

    private static int indexOf(byte[] haystack, byte[] needle) {
        outer:
        for (int i = 0; i + needle.length <= haystack.length; i++) {
            for (int j = 0; j < needle.length; j++) {
                if (haystack[i + j] != needle[j]) {
                    continue outer;
                }
            }
            return i;
        }
        return -1;
    }
}
