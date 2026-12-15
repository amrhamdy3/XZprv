// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;

import org.junit.Test;

public class KeyFileTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    @Test
    public void aSecretKeyRoundTripsThroughItsOwnFileFormat() throws Exception {
        KemKeyPair keyPair = HybridKem.generate(RANDOM);
        byte[] encoded = KeyFile.encodeSecret(keyPair.secretKey());
        assertEquals(KeyFile.SECRET_FILE_LENGTH, encoded.length);
        KemSecretKey decoded = KeyFile.decodeSecret(encoded);
        assertArrayEquals(keyPair.secretKey().classical(), decoded.classical());
        assertArrayEquals(keyPair.secretKey().postQuantum(), decoded.postQuantum());
        assertArrayEquals(keyPair.secretKey().postQuantumPublic(), decoded.postQuantumPublic());

        // The round trip has to be usable, not merely equal: seal with the public
        // key and open with the key that came back from the file.
        byte[] container = Vault.seal(
                "after a restart".getBytes(StandardCharsets.UTF_8),
                keyPair.publicKey(),
                Vault.KIND_WALLET,
                RANDOM);
        assertArrayEquals(
                "after a restart".getBytes(StandardCharsets.UTF_8),
                Vault.open(container, decoded, null));
    }

    @Test
    public void aDamagedKeyFileIsRefused() throws Exception {
        byte[] encoded = KeyFile.encodeSecret(HybridKem.generate(RANDOM).secretKey());

        expectRefusal(new byte[encoded.length], "not an XZprv Vault key file");
        expectRefusal(Bytes.copy(encoded, 0, encoded.length - 1), "not an XZprv Vault key file");

        byte[] wrongVersion = encoded.clone();
        wrongVersion[11] = 2;
        expectRefusal(wrongVersion, "version 2");
    }

    @Test
    public void aPublicKeyTravelsAsTextAndAsRawBytes() throws Exception {
        KemPublicKey publicKey = HybridKem.generate(RANDOM).publicKey();

        String text = KeyFile.exportPublicKey(publicKey);
        assertTrue(text.startsWith("xzprv-pq KEM public key v1\n"));
        assertEquals(
                publicKey.fingerprint(),
                KeyFile.importPublicKey(text.getBytes(StandardCharsets.UTF_8)).fingerprint());
        assertEquals(
                publicKey.fingerprint(),
                KeyFile.importPublicKey(publicKey.encoded()).fingerprint());

        String bare = text.substring("xzprv-pq KEM public key v1\n".length()).trim();
        assertEquals(
                publicKey.fingerprint(),
                KeyFile.importPublicKey(bare.getBytes(StandardCharsets.UTF_8)).fingerprint());

        // Line breaks inside the base64 body are fine: people paste wrapped text.
        String wrapped = "xzprv-pq KEM public key v1\n" + bare.substring(0, 40) + "\n"
                + bare.substring(40) + "\n";
        assertEquals(
                publicKey.fingerprint(),
                KeyFile.importPublicKey(wrapped.getBytes(StandardCharsets.UTF_8)).fingerprint());
    }

    @Test
    public void somethingThatIsNotAKeyIsRefused() throws Exception {
        expectImportRefusal("hello, this is not a key\n".getBytes(StandardCharsets.UTF_8));
        expectImportRefusal(new byte[0]);
        // The right length, but not a valid composite encoding.
        expectImportRefusal(new byte[Composite.KEM_PUBLIC_LENGTH]);
        // A base64 body of the wrong length.
        String shortBody = Base64Text.encode(new byte[100]);
        expectImportRefusal(shortBody.getBytes(StandardCharsets.UTF_8));
    }

    /**
     * docs/android-on-a-phone.md tells a reviewer to import this file to prove a
     * container sealed to another key is refused. If it stops parsing, the page
     * sends people down a path that cannot work, so the file is held to the test.
     */
    @Test
    public void theSampleKeyShippedForThePhoneCheckParses() throws Exception {
        java.nio.file.Path sample = null;
        for (String candidate : new String[] {
            "../samples/not-my-key.public.txt", "samples/not-my-key.public.txt"
        }) {
            java.nio.file.Path path = java.nio.file.Paths.get(candidate);
            if (java.nio.file.Files.isRegularFile(path)) {
                sample = path;
                break;
            }
        }
        assertTrue("android/samples/not-my-key.public.txt is missing", sample != null);
        KemPublicKey key = KeyFile.importPublicKey(java.nio.file.Files.readAllBytes(sample));
        assertEquals(16, key.fingerprint().split(" ").length);
        assertEquals(Composite.KEM_PUBLIC_LENGTH, key.encoded().length);
    }

    @Test
    public void aFingerprintIsSixteenGroupsOfFour() throws Exception {
        String fingerprint = HybridKem.generate(RANDOM).publicKey().fingerprint();
        String[] groups = fingerprint.split(" ");
        assertEquals(16, groups.length);
        for (String group : groups) {
            assertEquals(4, group.length());
            assertTrue(group, group.matches("[0-9A-F]{4}"));
        }
    }

    private static void expectRefusal(byte[] data, String message) {
        try {
            KeyFile.decodeSecret(data);
            fail("accepted a damaged key file");
        } catch (VaultException expected) {
            assertTrue("message was: " + expected.getMessage(),
                    expected.getMessage().contains(message));
        }
    }

    private static void expectImportRefusal(byte[] data) {
        try {
            KeyFile.importPublicKey(data);
            fail("accepted something that is not a public key");
        } catch (VaultException expected) {
            assertTrue(expected.getMessage(), !expected.getMessage().isEmpty());
        }
    }
}
