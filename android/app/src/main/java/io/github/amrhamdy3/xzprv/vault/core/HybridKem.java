// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;

import org.bouncycastle.crypto.AsymmetricCipherKeyPair;
import org.bouncycastle.crypto.SecretWithEncapsulation;
import org.bouncycastle.math.ec.rfc7748.X25519;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMExtractor;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMGenerator;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMKeyGenerationParameters;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMKeyPairGenerator;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMParameters;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMPrivateKeyParameters;
import org.bouncycastle.pqc.crypto.mlkem.MLKEMPublicKeyParameters;

/**
 * X25519 with ML-KEM-768, combined through one transcript hash. Specification
 * section 3.
 *
 * <pre>
 * transcript = H( label | len(ss_x25519) | ss_x25519 | len(ss_mlkem) | ss_mlkem
 *                      | len(ct_x25519) | ct_x25519 | len(ct_mlkem) | ct_mlkem
 *                      | len(pk_x25519) | pk_x25519 | len(pk_mlkem) | pk_mlkem )
 * </pre>
 *
 * <p>The combined secret has to be at least as strong as its stronger half, and
 * a break of either half must not hand over the whole secret on its own. That is
 * why both shared secrets, both ciphertexts and both public keys go into one
 * hash instead of being concatenated: a classical half rewritten by an attacker
 * who holds the secret for it changes the secret rather than being ignored.
 *
 * <p>The primitives come from BouncyCastle. Nothing here implements a cipher;
 * this class only assembles two of them the way the specification says.
 */
public final class HybridKem {

    static final byte[] KEM_LABEL = "xzprv-pq-hybrid-kem-v1".getBytes(StandardCharsets.US_ASCII);

    private static final MLKEMParameters PARAMETERS = MLKEMParameters.ml_kem_768;
    private static final int ML_KEM_768_SECRET_LENGTH = 2400;

    private HybridKem() {
    }

    /** One X25519 keypair and one ML-KEM-768 keypair, fresh. */
    public static KemKeyPair generate(SecureRandom random) throws VaultException {
        byte[] classicalSecret = new byte[Composite.X25519_LENGTH];
        X25519.generatePrivateKey(random, classicalSecret);
        byte[] classicalPublic = new byte[Composite.X25519_LENGTH];
        X25519.generatePublicKey(classicalSecret, 0, classicalPublic, 0);

        MLKEMKeyPairGenerator generator = new MLKEMKeyPairGenerator();
        generator.init(new MLKEMKeyGenerationParameters(random, PARAMETERS));
        AsymmetricCipherKeyPair pair = generator.generateKeyPair();
        byte[] postQuantumPublic = ((MLKEMPublicKeyParameters) pair.getPublic()).getEncoded();
        byte[] postQuantumSecret = ((MLKEMPrivateKeyParameters) pair.getPrivate()).getEncoded();

        if (postQuantumPublic.length != Composite.ML_KEM_768_PUBLIC_LENGTH) {
            throw new VaultException(
                    "the key generator produced an ML-KEM-768 public key of "
                            + postQuantumPublic.length + " bytes");
        }
        if (postQuantumSecret.length != ML_KEM_768_SECRET_LENGTH) {
            throw new VaultException(
                    "the key generator produced an ML-KEM-768 secret key of "
                            + postQuantumSecret.length + " bytes");
        }
        return new KemKeyPair(
                new KemPublicKey(classicalPublic, postQuantumPublic),
                new KemSecretKey(classicalSecret, postQuantumSecret, postQuantumPublic));
    }

    /** The public key that belongs to a secret key, derived rather than stored twice. */
    public static KemPublicKey publicKeyOf(KemSecretKey secretKey) throws VaultException {
        byte[] classicalPublic = new byte[Composite.X25519_LENGTH];
        X25519.generatePublicKey(secretKey.classical(), 0, classicalPublic, 0);
        return new KemPublicKey(classicalPublic, secretKey.postQuantumPublic());
    }

    /** Encapsulate to both halves and combine them into one 32-byte secret. */
    public static Encapsulation encapsulate(KemPublicKey recipient, SecureRandom random)
            throws VaultException {
        byte[] ephemeralSecret = new byte[Composite.X25519_LENGTH];
        X25519.generatePrivateKey(random, ephemeralSecret);
        byte[] ephemeralPublic = new byte[Composite.X25519_LENGTH];
        X25519.generatePublicKey(ephemeralSecret, 0, ephemeralPublic, 0);
        byte[] classicalShared = new byte[Composite.X25519_LENGTH];
        X25519.scalarMult(
                ephemeralSecret, 0, recipient.classical(), 0, classicalShared, 0);
        requireNonZero(classicalShared, "the recipient's X25519 key");

        SecretWithEncapsulation encapsulated;
        try {
            encapsulated = new MLKEMGenerator(random)
                    .generateEncapsulated(
                            new MLKEMPublicKeyParameters(PARAMETERS, recipient.postQuantum()));
        } catch (RuntimeException e) {
            throw new VaultException("the ML-KEM-768 half could not encapsulate: " + e.getMessage(), e);
        }
        byte[] postQuantumCiphertext = encapsulated.getEncapsulation();
        byte[] postQuantumShared = encapsulated.getSecret();

        KemCiphertext ciphertext = new KemCiphertext(ephemeralPublic, postQuantumCiphertext);
        byte[] secret = combine(
                classicalShared,
                postQuantumShared,
                ciphertext.classical(),
                ciphertext.postQuantum(),
                recipient.classical(),
                recipient.postQuantum());
        return new Encapsulation(ciphertext, secret);
    }

    /** Recover the same combined secret. Any mismatch raises. */
    public static byte[] decapsulate(KemSecretKey secretKey, KemCiphertext ciphertext)
            throws VaultException {
        byte[] classicalShared = new byte[Composite.X25519_LENGTH];
        byte[] classicalSecret = secretKey.classical();
        X25519.scalarMult(
                classicalSecret, 0, ciphertext.classical(), 0, classicalShared, 0);
        // A low-order point gives an all-zero secret. RFC 7748 says to reject it,
        // and the reference implementation does, so this refuses rather than
        // deriving a key from a value an attacker can force.
        requireNonZero(classicalShared, "the container's X25519 half");
        byte[] classicalPublic = new byte[Composite.X25519_LENGTH];
        X25519.generatePublicKey(classicalSecret, 0, classicalPublic, 0);

        byte[] postQuantumShared;
        try {
            postQuantumShared = new MLKEMExtractor(
                            new MLKEMPrivateKeyParameters(PARAMETERS, secretKey.postQuantum()))
                    .extractSecret(ciphertext.postQuantum());
        } catch (RuntimeException e) {
            throw new VaultException(
                    "the container's ML-KEM-768 half was refused: " + e.getMessage(), e);
        }

        return combine(
                classicalShared,
                postQuantumShared,
                ciphertext.classical(),
                ciphertext.postQuantum(),
                classicalPublic,
                secretKey.postQuantumPublic());
    }

    private static void requireNonZero(byte[] value, String what) throws VaultException {
        for (byte b : value) {
            if (b != 0) {
                return;
            }
        }
        throw new VaultException(what + " is a low-order point: the shared secret is all zero");
    }

    /** SHA-256 over the label and every part, each prefixed with its 4-byte length. */
    static byte[] combine(byte[]... parts) throws VaultException {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            digest.update(KEM_LABEL);
            for (byte[] part : parts) {
                digest.update(Bytes.uint32(part.length));
                digest.update(part);
            }
            return digest.digest();
        } catch (NoSuchAlgorithmException e) {
            throw new VaultException("SHA-256 is unavailable on this device", e);
        }
    }
}
