// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/** The ephemeral X25519 public key and the ML-KEM-768 ciphertext, together. */
public final class KemCiphertext {

    private final byte[] classical;
    private final byte[] postQuantum;

    public KemCiphertext(byte[] classical, byte[] postQuantum) {
        if (classical == null || classical.length != Composite.X25519_LENGTH) {
            throw new IllegalArgumentException("the X25519 ciphertext half must be 32 bytes");
        }
        if (postQuantum == null
                || postQuantum.length != Composite.ML_KEM_768_CIPHERTEXT_LENGTH) {
            throw new IllegalArgumentException("the ML-KEM-768 ciphertext must be 1088 bytes");
        }
        this.classical = classical.clone();
        this.postQuantum = postQuantum.clone();
    }

    public byte[] classical() {
        return classical.clone();
    }

    public byte[] postQuantum() {
        return postQuantum.clone();
    }

    public byte[] encoded() throws VaultException {
        return Composite.encodeKemCiphertext(classical, postQuantum);
    }
}
