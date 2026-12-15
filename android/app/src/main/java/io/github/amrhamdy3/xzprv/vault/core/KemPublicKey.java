// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** An X25519 public key with an ML-KEM-768 public key beside it. */
public final class KemPublicKey {

    private final byte[] classical;
    private final byte[] postQuantum;

    public KemPublicKey(byte[] classical, byte[] postQuantum) {
        if (classical == null || classical.length != Composite.X25519_LENGTH) {
            throw new IllegalArgumentException("the X25519 public key must be 32 bytes");
        }
        if (postQuantum == null
                || postQuantum.length != Composite.ML_KEM_768_PUBLIC_LENGTH) {
            throw new IllegalArgumentException("the ML-KEM-768 public key must be 1184 bytes");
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

    /** The 1,230-byte composite encoding: what a peer actually needs. */
    public byte[] encoded() throws VaultException {
        return Composite.encodeKemPublic(classical, postQuantum);
    }

    /**
     * SHA-256 of the composite encoding, as 16 groups of four hex characters.
     *
     * <p>This is the thing two people compare out of band. It covers both halves,
     * so a key whose classical half was swapped for another is a different
     * fingerprint, which is the point.
     */
    public String fingerprint() {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(encoded());
            String hex = Bytes.hex(digest).toUpperCase(java.util.Locale.ROOT);
            StringBuilder out = new StringBuilder();
            for (int i = 0; i < hex.length(); i += 4) {
                if (out.length() > 0) {
                    out.append(' ');
                }
                out.append(hex, i, i + 4);
            }
            return out.toString();
        } catch (VaultException | NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 is required and is always present", e);
        }
    }

    @Override
    public String toString() {
        return "KemPublicKey(" + fingerprint() + ")";
    }
}
