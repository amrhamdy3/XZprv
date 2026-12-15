// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/**
 * Canonical composite encodings, specification section 2.
 *
 * <pre>
 * composite = version(1) | type(1) | (alg(2) | length(4) | bytes) per component
 * </pre>
 *
 * <p>Everything is big-endian. There is exactly one valid encoding of a given
 * value: the version, the type byte, the algorithm identifier and the component
 * length are all fixed, and a parser rejects anything that does not match
 * exactly rather than reading the bytes that happen to be there. The type byte
 * is what stops one kind of value being read as another.
 *
 * <p>Secret keys are deliberately not encoded here: the specification defines no
 * secret-key encoding, so this app keeps its own (see {@link KeyFile}) instead of
 * inventing one that would look like the specification's.
 */
public final class Composite {

    public static final int VERSION = 0x01;

    public static final int TYPE_KEM_PUBLIC = 0x01;
    public static final int TYPE_KEM_CIPHERTEXT = 0x02;

    public static final int ALG_X25519 = 0x0001;
    public static final int ALG_ML_KEM_768 = 0x0002;

    public static final int X25519_LENGTH = 32;
    public static final int ML_KEM_768_PUBLIC_LENGTH = 1184;
    public static final int ML_KEM_768_CIPHERTEXT_LENGTH = 1088;

    /** 2 + 2*(2+4) + 32 + 1184. */
    public static final int KEM_PUBLIC_LENGTH = 1230;
    /** 2 + 2*(2+4) + 32 + 1088. */
    public static final int KEM_CIPHERTEXT_LENGTH = 1134;

    private Composite() {
    }

    public static byte[] encodeKemPublic(byte[] classical, byte[] postQuantum)
            throws VaultException {
        return pack(TYPE_KEM_PUBLIC, classical, ML_KEM_768_PUBLIC_LENGTH, postQuantum);
    }

    public static byte[] encodeKemCiphertext(byte[] classical, byte[] postQuantum)
            throws VaultException {
        return pack(TYPE_KEM_CIPHERTEXT, classical, ML_KEM_768_CIPHERTEXT_LENGTH, postQuantum);
    }

    public static KemPublicKey decodeKemPublic(byte[] data) throws VaultException {
        byte[][] parts = unpack(data, TYPE_KEM_PUBLIC);
        return new KemPublicKey(parts[0], parts[1]);
    }

    public static KemCiphertext decodeKemCiphertext(byte[] data) throws VaultException {
        byte[][] parts = unpack(data, TYPE_KEM_CIPHERTEXT);
        return new KemCiphertext(parts[0], parts[1]);
    }

    private static byte[] pack(int type, byte[] classical, int postQuantumLength, byte[] postQuantum)
            throws VaultException {
        if (classical == null || classical.length != X25519_LENGTH) {
            throw new VaultException(
                    "the X25519 component of a " + typeName(type) + " must be "
                            + X25519_LENGTH + " bytes");
        }
        if (postQuantum == null || postQuantum.length != postQuantumLength) {
            throw new VaultException(
                    "the ML-KEM-768 component of a " + typeName(type) + " must be "
                            + postQuantumLength + " bytes");
        }
        return Bytes.concat(
                new byte[] {(byte) VERSION, (byte) type},
                component(ALG_X25519, classical),
                component(ALG_ML_KEM_768, postQuantum));
    }

    private static byte[] component(int algorithm, byte[] value) {
        return Bytes.concat(
                new byte[] {(byte) (algorithm >>> 8), (byte) algorithm},
                Bytes.uint32(value.length),
                value);
    }

    private static byte[][] unpack(byte[] data, int type) throws VaultException {
        if (data == null || data.length < 2) {
            throw new VaultException("too short to be a composite encoding");
        }
        if ((data[0] & 0xff) != VERSION) {
            throw new VaultException("unknown encoding version " + (data[0] & 0xff));
        }
        if ((data[1] & 0xff) != type) {
            throw new VaultException(String.format(
                    "expected a %s (type 0x%02x), found type 0x%02x",
                    typeName(type), type, data[1] & 0xff));
        }
        int postQuantumLength =
                type == TYPE_KEM_PUBLIC
                        ? ML_KEM_768_PUBLIC_LENGTH
                        : ML_KEM_768_CIPHERTEXT_LENGTH;
        int[] algorithms = {ALG_X25519, ALG_ML_KEM_768};
        int[] lengths = {X25519_LENGTH, postQuantumLength};
        byte[][] parts = new byte[2][];
        int offset = 2;
        for (int i = 0; i < algorithms.length; i++) {
            if (offset + 6 > data.length) {
                throw new VaultException("truncated component header");
            }
            int found = ((data[offset] & 0xff) << 8) | (data[offset + 1] & 0xff);
            if (found != algorithms[i]) {
                throw new VaultException(String.format(
                        "component expects algorithm 0x%04x, found 0x%04x", algorithms[i], found));
            }
            int length = Bytes.readUint32(data, offset + 2);
            if (length != lengths[i]) {
                throw new VaultException(String.format(
                        "%s component 0x%04x must be %d bytes, got %d",
                        typeName(type), algorithms[i], lengths[i], length));
            }
            offset += 6;
            if (offset + length > data.length) {
                throw new VaultException("truncated component");
            }
            parts[i] = Bytes.copy(data, offset, length);
            offset += length;
        }
        if (offset != data.length) {
            throw new VaultException("trailing bytes after the last component");
        }
        return parts;
    }

    private static String typeName(int type) {
        switch (type) {
            case TYPE_KEM_PUBLIC:
                return "KEM public key";
            case TYPE_KEM_CIPHERTEXT:
                return "KEM ciphertext";
            default:
                return "value of type 0x" + Integer.toHexString(type);
        }
    }
}
