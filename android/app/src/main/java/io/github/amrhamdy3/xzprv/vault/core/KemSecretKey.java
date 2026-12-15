// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/**
 * A hybrid secret key: the X25519 secret, the ML-KEM-768 secret, and the ML-KEM
 * public key that belongs to it.
 *
 * <p>The public half is kept beside the secret because the transcript hash that
 * produces the shared secret covers both public keys, so the decapsulator needs
 * its own ML-KEM public key to reproduce the same secret. The reference
 * implementation keeps it for the same reason.
 */
public final class KemSecretKey {

    private final byte[] classical;
    private final byte[] postQuantum;
    private final byte[] postQuantumPublic;

    public KemSecretKey(byte[] classical, byte[] postQuantum, byte[] postQuantumPublic) {
        if (classical == null || classical.length != Composite.X25519_LENGTH) {
            throw new IllegalArgumentException("the X25519 secret key must be 32 bytes");
        }
        if (postQuantum == null || postQuantum.length != 2400) {
            throw new IllegalArgumentException("the ML-KEM-768 secret key must be 2400 bytes");
        }
        if (postQuantumPublic == null
                || postQuantumPublic.length != Composite.ML_KEM_768_PUBLIC_LENGTH) {
            throw new IllegalArgumentException("the ML-KEM-768 public key must be 1184 bytes");
        }
        this.classical = classical.clone();
        this.postQuantum = postQuantum.clone();
        this.postQuantumPublic = postQuantumPublic.clone();
    }

    public byte[] classical() {
        return classical.clone();
    }

    public byte[] postQuantum() {
        return postQuantum.clone();
    }

    public byte[] postQuantumPublic() {
        return postQuantumPublic.clone();
    }
}
