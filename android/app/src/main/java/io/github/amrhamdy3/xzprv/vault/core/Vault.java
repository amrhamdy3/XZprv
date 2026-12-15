// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;

import javax.crypto.AEADBadTagException;
import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * The sealed container: a wallet file or a backup, encrypted to a hybrid key.
 *
 * <pre>
 * offset  field                                        bytes
 * 0       magic "XZPQVLT1"                               8
 * 8       version, 0x01                                  1
 * 9       kind: 0x01 wallet, 0x02 backup                 1
 * 10      key derivation: 0x01 HKDF-SHA256               1
 * 11      AEAD: 0x01 AES-256-GCM                         1
 * 12      KEM public key length, 1230                    4
 * 16      KEM public key, composite encoding          1230
 * 1246    KEM ciphertext length, 1134                    4
 * 1250    KEM ciphertext, composite encoding          1134
 * 2384    nonce, random                                12
 * 2396    ciphertext, then the 16-byte GCM tag
 * </pre>
 *
 * <p>Everything before the ciphertext is the header, and the header is the AEAD's
 * associated data, so a relabelled or edited header cannot be opened. The key is
 * HKDF-SHA256 over the hybrid shared secret with the version, the kind and the
 * AEAD in the info string, so a container relabelled from wallet to backup
 * derives a different key as well as failing authentication.
 *
 * <p>This is a second implementation of the format, written against
 * {@code xzprv-pq/docs/vault.md}. The tests in {@code VaultInteropTest} hold it
 * to containers produced by the reference implementation and to containers this
 * implementation produces, opened by the reference implementation.
 */
public final class Vault {

    public static final byte[] MAGIC = "XZPQVLT1".getBytes(StandardCharsets.US_ASCII);
    public static final int VERSION = 0x01;

    public static final int KIND_WALLET = 0x01;
    public static final int KIND_BACKUP = 0x02;

    static final int KDF_HKDF_SHA256 = 0x01;
    static final int AEAD_AES_256_GCM = 0x01;

    static final byte[] KDF_LABEL = "xzprv-pq-vault-v1".getBytes(StandardCharsets.US_ASCII);
    static final int NONCE_SIZE = 12;
    public static final int TAG_SIZE = 16;
    static final int KEY_SIZE = 32;

    public static final int HEADER_LENGTH = 2396;
    public static final int OVERHEAD_BYTES = HEADER_LENGTH + TAG_SIZE;

    private static final int MAX_PAYLOAD = 64 * 1024 * 1024;

    private Vault() {
    }

    public static String kindName(int kind) {
        switch (kind) {
            case KIND_WALLET:
                return "wallet";
            case KIND_BACKUP:
                return "backup";
            default:
                return "kind 0x" + Integer.toHexString(kind);
        }
    }

    public static void requireKind(int kind) throws VaultException {
        if (kind != KIND_WALLET && kind != KIND_BACKUP) {
            throw new VaultException("unknown container kind: " + kind);
        }
    }

    /** Encrypt a wallet file or a backup to a hybrid public key. */
    public static byte[] seal(byte[] plaintext, KemPublicKey recipient, int kind, SecureRandom random)
            throws VaultException {
        requireKind(kind);
        if (plaintext == null) {
            throw new VaultException("the plaintext is bytes");
        }
        if (plaintext.length > MAX_PAYLOAD) {
            throw new VaultException(
                    "this build seals files up to " + (MAX_PAYLOAD / (1024 * 1024)) + " MiB; that file is "
                            + plaintext.length + " bytes");
        }
        Encapsulation encapsulation = HybridKem.encapsulate(recipient, random);
        byte[] nonce = new byte[NONCE_SIZE];
        random.nextBytes(nonce);
        byte[] header = buildHeader(kind, recipient, encapsulation.ciphertext(), nonce);
        byte[] key = deriveKey(encapsulation.secret(), kind);
        return Bytes.concat(header, gcm(Cipher.ENCRYPT_MODE, key, nonce, header, plaintext));
    }

    /** Recover the file inside a container. Any alteration is a refusal. */
    public static byte[] open(byte[] container, KemSecretKey recipient, Integer expectKind)
            throws VaultException {
        Header parsed = parseHeader(container);
        if (expectKind != null && parsed.kind() != expectKind.intValue()) {
            throw new VaultException(
                    "this container holds a " + parsed.kindName() + ", not a "
                            + kindName(expectKind.intValue()));
        }
        if (!java.util.Arrays.equals(
                parsed.recipient().postQuantum(), recipient.postQuantumPublic())) {
            throw new VaultException("this container is sealed to a different recipient key");
        }
        byte[] secret = HybridKem.decapsulate(recipient, parsed.kemCiphertext());
        byte[] key = deriveKey(secret, parsed.kind());
        return gcm(
                Cipher.DECRYPT_MODE,
                key,
                parsed.nonce(),
                parsed.raw(),
                Bytes.copy(container, HEADER_LENGTH, container.length - HEADER_LENGTH));
    }

    /** Read the header without a key. Every field is checked, not assumed. */
    public static Header parseHeader(byte[] container) throws VaultException {
        if (container == null) {
            throw new VaultException("a container is bytes");
        }
        if (container.length < HEADER_LENGTH + TAG_SIZE) {
            throw new VaultException(
                    "too short to be a container: " + container.length + " bytes, at least "
                            + (HEADER_LENGTH + TAG_SIZE) + " needed");
        }
        for (int i = 0; i < MAGIC.length; i++) {
            if (container[i] != MAGIC[i]) {
                throw new VaultException("not a sealed XZprv container: the magic does not match");
            }
        }
        int version = container[8] & 0xff;
        int kind = container[9] & 0xff;
        int kdf = container[10] & 0xff;
        int aead = container[11] & 0xff;
        if (version != VERSION) {
            throw new VaultException("unsupported container version: " + version);
        }
        if (kind != KIND_WALLET && kind != KIND_BACKUP) {
            throw new VaultException("unknown container kind: " + kind);
        }
        if (kdf != KDF_HKDF_SHA256) {
            throw new VaultException("unknown key derivation identifier: " + kdf);
        }
        if (aead != AEAD_AES_256_GCM) {
            throw new VaultException("unknown AEAD identifier: " + aead);
        }

        int position = 12;
        int publicLength = Bytes.readUint32(container, position);
        position += 4;
        if (publicLength != Composite.KEM_PUBLIC_LENGTH) {
            throw new VaultException(
                    "the KEM public key length is " + publicLength + ", this format fixes "
                            + Composite.KEM_PUBLIC_LENGTH);
        }
        byte[] encodedPublic = Bytes.copy(container, position, publicLength);
        position += publicLength;
        int ciphertextLength = Bytes.readUint32(container, position);
        position += 4;
        if (ciphertextLength != Composite.KEM_CIPHERTEXT_LENGTH) {
            throw new VaultException(
                    "the KEM ciphertext length is " + ciphertextLength + ", this format fixes "
                            + Composite.KEM_CIPHERTEXT_LENGTH);
        }
        byte[] encodedCiphertext = Bytes.copy(container, position, ciphertextLength);
        position += ciphertextLength;
        byte[] nonce = Bytes.copy(container, position, NONCE_SIZE);
        position += NONCE_SIZE;
        if (position != HEADER_LENGTH) {
            throw new VaultException("the header is not the length this format fixes");
        }

        KemPublicKey publicKey;
        KemCiphertext ciphertext;
        try {
            publicKey = Composite.decodeKemPublic(encodedPublic);
            ciphertext = Composite.decodeKemCiphertext(encodedCiphertext);
        } catch (VaultException e) {
            throw new VaultException(
                    "the key material is not a valid composite encoding: " + e.getMessage(), e);
        }

        return new Header(
                version,
                kind,
                kdf,
                aead,
                publicKey,
                ciphertext,
                nonce,
                Bytes.copy(container, 0, HEADER_LENGTH),
                container.length - HEADER_LENGTH - TAG_SIZE);
    }

    /** What a container says about itself, without a key and without opening it. */
    public static String[] describe(byte[] container) throws VaultException {
        Header parsed = parseHeader(container);
        return new String[] {
            "version: " + parsed.version(),
            "kind: " + parsed.kindName(),
            "key derivation: HKDF-SHA256",
            "AEAD: AES-256-GCM",
            "key agreement: X25519 + ML-KEM-768",
            "sealed to: " + parsed.recipient().fingerprint(),
            "payload: " + parsed.payloadLength() + " bytes",
            "container: " + container.length + " bytes"
        };
    }

    private static byte[] buildHeader(
            int kind, KemPublicKey recipient, KemCiphertext ciphertext, byte[] nonce)
            throws VaultException {
        requireKind(kind);
        byte[] encodedPublic = recipient.encoded();
        byte[] encodedCiphertext = ciphertext.encoded();
        if (encodedPublic.length != Composite.KEM_PUBLIC_LENGTH
                || encodedCiphertext.length != Composite.KEM_CIPHERTEXT_LENGTH) {
            throw new VaultException(
                    "the encoded key material is not the length this container format fixes");
        }
        if (nonce.length != NONCE_SIZE) {
            throw new VaultException("a nonce must be " + NONCE_SIZE + " bytes");
        }
        return Bytes.concat(
                MAGIC,
                new byte[] {
                    (byte) VERSION, (byte) kind, (byte) KDF_HKDF_SHA256, (byte) AEAD_AES_256_GCM
                },
                Bytes.uint32(encodedPublic.length),
                encodedPublic,
                Bytes.uint32(encodedCiphertext.length),
                encodedCiphertext,
                nonce);
    }

    static byte[] deriveKey(byte[] secret, int kind) throws VaultException {
        byte[] info = Bytes.concat(
                KDF_LABEL,
                new byte[] {(byte) VERSION, (byte) kind, (byte) AEAD_AES_256_GCM});
        return Hkdf.derive(secret, new byte[0], info, KEY_SIZE);
    }

    private static byte[] gcm(int mode, byte[] key, byte[] nonce, byte[] associated, byte[] input)
            throws VaultException {
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(mode, new SecretKeySpec(key, "AES"), new GCMParameterSpec(TAG_SIZE * 8, nonce));
            cipher.updateAAD(associated);
            return cipher.doFinal(input);
        } catch (AEADBadTagException e) {
            throw new VaultException(
                    "the container did not authenticate: it was altered, or it was sealed to "
                            + "another key",
                    e);
        } catch (GeneralSecurityException e) {
            throw new VaultException("AES-256-GCM failed: " + e.getMessage(), e);
        }
    }
}
