// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/**
 * What a container says about itself, read without a key.
 *
 * <p>This is the one part of a sealed container a person can check for
 * themselves: which key it is sealed to, whether it is a wallet or a backup, and
 * how big the file inside it is. It authenticates only when the container is
 * opened, so a header read here is a claim to be checked, not a proof.
 */
public final class Header {

    private final int version;
    private final int kind;
    private final int kdf;
    private final int aead;
    private final KemPublicKey kemPublic;
    private final KemCiphertext kemCiphertext;
    private final byte[] nonce;
    private final byte[] raw;
    private final int payloadLength;

    Header(
            int version,
            int kind,
            int kdf,
            int aead,
            KemPublicKey kemPublic,
            KemCiphertext kemCiphertext,
            byte[] nonce,
            byte[] raw,
            int payloadLength) {
        this.version = version;
        this.kind = kind;
        this.kdf = kdf;
        this.aead = aead;
        this.kemPublic = kemPublic;
        this.kemCiphertext = kemCiphertext;
        this.nonce = nonce.clone();
        this.raw = raw.clone();
        this.payloadLength = payloadLength;
    }

    public int version() {
        return version;
    }

    public int kind() {
        return kind;
    }

    public String kindName() {
        return Vault.kindName(kind);
    }

    public int kdf() {
        return kdf;
    }

    public int aead() {
        return aead;
    }

    /** The recipient key this container names: whose key opens it. */
    public KemPublicKey recipient() {
        return kemPublic;
    }

    public KemCiphertext kemCiphertext() {
        return kemCiphertext;
    }

    public byte[] nonce() {
        return nonce.clone();
    }

    public byte[] raw() {
        return raw.clone();
    }

    /** Bytes inside the container, before the 16-byte tag. */
    public int payloadLength() {
        return payloadLength;
    }
}
