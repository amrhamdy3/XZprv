// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/** What one encapsulation produces: the ciphertext to publish, and the secret to keep. */
public final class Encapsulation {

    private final KemCiphertext ciphertext;
    private final byte[] secret;

    public Encapsulation(KemCiphertext ciphertext, byte[] secret) {
        this.ciphertext = ciphertext;
        this.secret = secret.clone();
    }

    public KemCiphertext ciphertext() {
        return ciphertext;
    }

    public byte[] secret() {
        return secret.clone();
    }
}
