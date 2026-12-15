// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import java.nio.charset.StandardCharsets;

/**
 * The app's own key storage format, and the text form of a public key.
 *
 * <p>This is deliberately <em>not</em> part of the specification: the
 * specification defines no secret-key encoding, and inventing one that looked
 * like the specification's would invite other implementations to copy a format
 * that was never reviewed. So the secret key is stored in a container that names
 * itself as this app's, and a public key is exchanged in the specification's own
 * composite encoding, wrapped in a line of text that says what it is.
 *
 * <pre>
 * secret key file = magic "XZPVAULTKEY" | version 0x01
 *                 | X25519 secret (32) | ML-KEM-768 secret (2400)
 *                 | ML-KEM-768 public (1184)
 * </pre>
 */
public final class KeyFile {

    private static final byte[] MAGIC = "XZPVAULTKEY".getBytes(StandardCharsets.US_ASCII);
    public static final int VERSION = 1;
    private static final int X25519 = Composite.X25519_LENGTH;
    private static final int ML_KEM_SECRET = 2400;
    private static final int ML_KEM_PUBLIC = Composite.ML_KEM_768_PUBLIC_LENGTH;

    public static final int SECRET_FILE_LENGTH = MAGIC.length + 1 + X25519 + ML_KEM_SECRET + ML_KEM_PUBLIC;

    static final String PUBLIC_KEY_HEADER = "xzprv-pq KEM public key v1";

    private KeyFile() {
    }

    public static byte[] encodeSecret(KemSecretKey secretKey) {
        return Bytes.concat(
                MAGIC,
                new byte[] {(byte) VERSION},
                secretKey.classical(),
                secretKey.postQuantum(),
                secretKey.postQuantumPublic());
    }

    public static KemSecretKey decodeSecret(byte[] data) throws VaultException {
        if (data == null || data.length != SECRET_FILE_LENGTH) {
            throw new VaultException(
                    "this is not an XZprv Vault key file: expected " + SECRET_FILE_LENGTH
                            + " bytes, found " + (data == null ? 0 : data.length));
        }
        for (int i = 0; i < MAGIC.length; i++) {
            if (data[i] != MAGIC[i]) {
                throw new VaultException("this is not an XZprv Vault key file");
            }
        }
        if ((data[MAGIC.length] & 0xff) != VERSION) {
            throw new VaultException(
                    "this key file is version " + (data[MAGIC.length] & 0xff)
                            + "; this build reads version " + VERSION);
        }
        int offset = MAGIC.length + 1;
        byte[] classical = Bytes.copy(data, offset, X25519);
        offset += X25519;
        byte[] postQuantum = Bytes.copy(data, offset, ML_KEM_SECRET);
        offset += ML_KEM_SECRET;
        byte[] postQuantumPublic = Bytes.copy(data, offset, ML_KEM_PUBLIC);
        try {
            return new KemSecretKey(classical, postQuantum, postQuantumPublic);
        } catch (IllegalArgumentException e) {
            throw new VaultException("this key file is damaged: " + e.getMessage(), e);
        }
    }

    /** The public key as a small text file: one line saying what it is, then base64. */
    public static String exportPublicKey(KemPublicKey publicKey) throws VaultException {
        return PUBLIC_KEY_HEADER + "\n" + Base64Text.encode(publicKey.encoded()) + "\n";
    }

    /**
     * Read a public key from what someone sent: the text form above, a bare
     * base64 body, or the raw 1,230-byte composite encoding.
     */
    public static KemPublicKey importPublicKey(byte[] data) throws VaultException {
        if (data == null || data.length == 0) {
            throw new VaultException("that file is empty");
        }
        if (data.length == Composite.KEM_PUBLIC_LENGTH) {
            return Composite.decodeKemPublic(data);
        }
        String text = new String(data, StandardCharsets.UTF_8).trim();
        if (text.startsWith(PUBLIC_KEY_HEADER)) {
            text = text.substring(PUBLIC_KEY_HEADER.length()).trim();
        }
        byte[] decoded;
        try {
            decoded = Base64Text.decode(text);
        } catch (IllegalArgumentException e) {
            throw new VaultException(
                    "that file is not a public key: it is neither the 1,230-byte composite "
                            + "encoding nor the text form (" + e.getMessage() + ")",
                    e);
        }
        if (decoded.length != Composite.KEM_PUBLIC_LENGTH) {
            throw new VaultException(
                    "that public key is " + decoded.length + " bytes; this format fixes "
                            + Composite.KEM_PUBLIC_LENGTH);
        }
        return Composite.decodeKemPublic(decoded);
    }
}
