// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.security.SecureRandom;

import org.junit.Test;

/**
 * The format has two implementations, so this test is the thing that keeps them
 * the same: containers the reference implementation sealed are opened here, and
 * containers sealed here are written out for the reference implementation to
 * open (android/scripts/check_java_containers.py).
 */
public class VaultInteropTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    @Test
    public void everyContainerTheReferenceSealedOpensHere() throws Exception {
        InteropVectors vectors = InteropVectors.load();
        KemSecretKey secretKey = vectors.secretKey();
        for (InteropVectors.Vector vector : vectors.vectors) {
            byte[] opened = Vault.open(vector.container, secretKey, null);
            assertArrayEquals(
                    "vector " + vector.name + " did not open to the plaintext the reference sealed",
                    vector.plaintext,
                    opened);

            Header header = Vault.parseHeader(vector.container);
            assertEquals("vector " + vector.name + " kind", vector.kind, header.kind());
            assertEquals(
                    "vector " + vector.name + " recipient",
                    Bytes.hex(vectors.publicComposite),
                    Bytes.hex(header.recipient().encoded()));
            assertEquals(
                    "vector " + vector.name + " payload length",
                    vector.plaintext.length,
                    header.payloadLength());
            assertEquals(
                    "vector " + vector.name + " overhead",
                    vector.plaintext.length + Vault.OVERHEAD_BYTES,
                    vector.container.length);

            assertArrayEquals(
                    vector.plaintext, Vault.open(vector.container, secretKey, vector.kind));
            int otherKind = vector.kind == Vault.KIND_WALLET ? Vault.KIND_BACKUP : Vault.KIND_WALLET;
            try {
                Vault.open(vector.container, secretKey, otherKind);
                fail("a " + Vault.kindName(vector.kind) + " container opened as a "
                        + Vault.kindName(otherKind));
            } catch (VaultException expected) {
                assertTrue(expected.getMessage().contains("not a"));
            }
        }
    }

    @Test
    public void theHeaderSaysWhatTheContainerIsSealedToWithoutAKey() throws Exception {
        InteropVectors vectors = InteropVectors.load();
        InteropVectors.Vector vector = vectors.vectors.get(0);
        KemPublicKey recipient = Vault.parseHeader(vector.container).recipient();
        String text = String.join("\n", Vault.describe(vector.container));
        assertTrue(text, text.contains("kind: " + Vault.kindName(vector.kind)));
        assertTrue(text, text.contains("key agreement: X25519 + ML-KEM-768"));
        assertTrue(text, text.contains("sealed to: " + recipient.fingerprint()));
        assertTrue(text, text.contains("payload: " + vector.plaintext.length + " bytes"));
    }

    @Test
    public void aRewrittenClassicalHalfIsRefused() throws Exception {
        InteropVectors vectors = InteropVectors.load();
        KemSecretKey secretKey = vectors.secretKey();
        assertTrue("the vector file carries the attack case", !vectors.attacks.isEmpty());
        for (InteropVectors.Vector attack : vectors.attacks) {
            // The header parses: the attack is inside the transcript, not in a
            // field a parser could reject for shape alone.
            Header header = Vault.parseHeader(attack.container);
            assertEquals(Vault.KIND_BACKUP, header.kind());
            try {
                Vault.open(attack.container, secretKey, null);
                fail("the " + attack.name + " container opened; the hybrid transcript did not hold");
            } catch (VaultException expected) {
                assertTrue(
                        "refusal was: " + expected.getMessage(),
                        expected.getMessage().contains("did not authenticate"));
            }
        }
    }

    @Test
    public void containersSealedHereAreWrittenOutForTheReferenceToOpen() throws Exception {
        InteropVectors vectors = InteropVectors.load();
        KemPublicKey recipient = Composite.decodeKemPublic(vectors.publicComposite);
        Path output = Paths.get(
                System.getProperty("xzprv.interop.output", "build/java-sealed.txt"));
        StringBuilder lines = new StringBuilder();
        lines.append("# sealed by the Android implementation, for the reference to open\n");
        lines.append("pk_composite=").append(Bytes.hex(vectors.publicComposite)).append('\n');

        byte[][] plaintexts = {
            new byte[0],
            "sealed on a phone\n".getBytes(StandardCharsets.UTF_8),
            pattern(1),
            pattern(1024),
            pattern(4096),
            pattern(65536)
        };
        int[] kinds = {
            Vault.KIND_WALLET, Vault.KIND_BACKUP, Vault.KIND_BACKUP,
            Vault.KIND_WALLET, Vault.KIND_BACKUP, Vault.KIND_WALLET
        };
        for (int index = 0; index < plaintexts.length; index++) {
            byte[] container = Vault.seal(plaintexts[index], recipient, kinds[index], RANDOM);
            byte[] again = Vault.seal(plaintexts[index], recipient, kinds[index], RANDOM);
            assertTrue(
                    "two seals of the same file produced the same container",
                    !java.util.Arrays.equals(container, again));
            assertEquals(plaintexts[index].length + Vault.OVERHEAD_BYTES, container.length);
            lines.append("case.").append(index).append(".kind=").append(kinds[index]).append('\n');
            lines.append("case.").append(index).append(".plaintext=")
                    .append(Bytes.hex(plaintexts[index])).append('\n');
            lines.append("case.").append(index).append(".container=")
                    .append(Bytes.hex(container)).append('\n');
        }
        Path parent = output.toAbsolutePath().getParent();
        if (parent != null) {
            Files.createDirectories(parent);
        }
        Files.write(output, lines.toString().getBytes(StandardCharsets.UTF_8));
        assertTrue("wrote " + output, Files.size(output) > 0);
    }

    @Test
    public void aKeyGeneratedHereSealsAndOpensItsOwnContainers() throws Exception {
        String previous = null;
        for (int round = 0; round < 3; round++) {
            KemKeyPair keyPair = HybridKem.generate(RANDOM);
            byte[] plaintext = pattern(777);
            byte[] container = Vault.seal(plaintext, keyPair.publicKey(), Vault.KIND_BACKUP, RANDOM);
            assertArrayEquals(
                    plaintext, Vault.open(container, keyPair.secretKey(), Vault.KIND_BACKUP));
            assertEquals(
                    Bytes.hex(keyPair.publicKey().encoded()),
                    Bytes.hex(Vault.parseHeader(container).recipient().encoded()));
            assertTrue(
                    "two generated keys share a fingerprint",
                    previous == null || !previous.equals(keyPair.publicKey().fingerprint()));
            previous = keyPair.publicKey().fingerprint();
        }
    }

    @Test
    public void theOverheadIsTheOneTheFormatFixes() {
        assertEquals(2412, Vault.OVERHEAD_BYTES);
        assertEquals(2396, Vault.HEADER_LENGTH);
        assertEquals(1230, Composite.KEM_PUBLIC_LENGTH);
        assertEquals(1134, Composite.KEM_CIPHERTEXT_LENGTH);
    }

    static byte[] pattern(int length) {
        byte[] out = new byte[length];
        for (int index = 0; index < length; index++) {
            out[index] = (byte) ((index * 7 + 11) & 0xFF);
        }
        return out;
    }
}
