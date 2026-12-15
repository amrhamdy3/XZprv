// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/** One hybrid keypair, as generated on the device. */
public final class KemKeyPair {

    private final KemPublicKey publicKey;
    private final KemSecretKey secretKey;

    public KemKeyPair(KemPublicKey publicKey, KemSecretKey secretKey) {
        this.publicKey = publicKey;
        this.secretKey = secretKey;
    }

    public KemPublicKey publicKey() {
        return publicKey;
    }

    public KemSecretKey secretKey() {
        return secretKey;
    }
}
