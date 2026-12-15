// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

import java.security.GeneralSecurityException;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * HKDF with SHA-256 (RFC 5869), the one key derivation this format uses.
 *
 * <p>An empty salt is the 32 zero bytes RFC 5869 section 2.2 specifies, which is
 * also what an empty HMAC key amounts to, so the two spellings agree.
 */
public final class Hkdf {

    private static final int HASH_LENGTH = 32;
    private static final String MAC = "HmacSHA256";

    private Hkdf() {
    }

    public static byte[] derive(byte[] inputKeyMaterial, byte[] salt, byte[] info, int length)
            throws VaultException {
        if (length <= 0 || length > 255 * HASH_LENGTH) {
            throw new VaultException("an HKDF output of " + length + " bytes is out of range");
        }
        try {
            Mac mac = Mac.getInstance(MAC);
            byte[] effectiveSalt = (salt == null || salt.length == 0) ? new byte[HASH_LENGTH] : salt;
            mac.init(new SecretKeySpec(effectiveSalt, MAC));
            byte[] pseudorandomKey = mac.doFinal(inputKeyMaterial);

            mac.init(new SecretKeySpec(pseudorandomKey, MAC));
            byte[] output = new byte[length];
            byte[] block = new byte[0];
            int position = 0;
            int counter = 1;
            while (position < length) {
                mac.update(block);
                mac.update(info);
                mac.update((byte) counter);
                block = mac.doFinal();
                int take = Math.min(block.length, length - position);
                System.arraycopy(block, 0, output, position, take);
                position += take;
                counter++;
            }
            return output;
        } catch (GeneralSecurityException e) {
            throw new VaultException("HKDF-SHA256 is unavailable on this device", e);
        }
    }
}
