// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.security.KeyStore;
import java.security.SecureRandom;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

import io.github.amrhamdy3.xzprv.vault.core.KemKeyPair;
import io.github.amrhamdy3.xzprv.vault.core.KemPublicKey;
import io.github.amrhamdy3.xzprv.vault.core.KemSecretKey;
import io.github.amrhamdy3.xzprv.vault.core.KeyFile;
import io.github.amrhamdy3.xzprv.vault.core.HybridKem;
import io.github.amrhamdy3.xzprv.vault.core.VaultException;

/**
 * Where this device's key lives.
 *
 * <p>The secret key is written as the app's own key file, and that file is
 * itself encrypted with an AES-256-GCM key that lives in the Android keystore
 * and cannot be read out of it. So a copy of the file, taken from a rooted
 * device or an extracted backup, is not a copy of the key. The keystore key is
 * not tied to a lock screen: this app must work on a phone with none, and the
 * threat it answers is a copy of the file, not a person holding an unlocked
 * phone.
 *
 * <p>If the keystore refuses, this refuses. Storing the key unwrapped as a
 * fallback would quietly turn "sealed to this device" into "sealed to a file
 * anybody can copy".
 */
final class VaultStore {

    private static final String KEY_FILE = "vault-key.bin";
    private static final String SEALING_KEY_FILE = "sealing-key.bin";
    private static final String WRAP_ALIAS = "xzprv-vault-wrap-v1";
    private static final int IV_BYTES = 12;
    private static final int TAG_BITS = 128;

    static final class StoreException extends Exception {
        private static final long serialVersionUID = 1L;

        StoreException(String message) {
            super(message);
        }

        StoreException(String message, Throwable cause) {
            super(message, cause);
        }
    }

    private final Context context;
    private final SecureRandom random = new SecureRandom();

    VaultStore(Context context) {
        this.context = context.getApplicationContext();
    }

    boolean hasIdentity() {
        return keyFile().isFile();
    }

    /** The key on this device. */
    KemKeyPair identity() throws StoreException {
        try {
            KemSecretKey secretKey = KeyFile.decodeSecret(unwrap(read(keyFile())));
            return new KemKeyPair(HybridKem.publicKeyOf(secretKey), secretKey);
        } catch (VaultException e) {
            throw new StoreException("the key on this device could not be read: " + e.getMessage(), e);
        } catch (Exception e) {
            throw new StoreException(
                    "the key on this device could not be unwrapped by this phone's keystore: "
                            + e.getMessage(),
                    e);
        }
    }

    /** Make a new key on this device, replacing any key already there. */
    KemKeyPair createIdentity() throws StoreException {
        try {
            KemKeyPair keyPair = HybridKem.generate(random);
            write(keyFile(), wrap(KeyFile.encodeSecret(keyPair.secretKey())));
            return keyPair;
        } catch (VaultException e) {
            throw new StoreException("a key could not be generated: " + e.getMessage(), e);
        } catch (Exception e) {
            throw new StoreException(
                    "this phone's keystore would not create a wrapping key, so no key was stored: "
                            + e.getMessage(),
                    e);
        }
    }

    boolean hasImportedSealingKey() {
        return sealingKeyFile().isFile();
    }

    /**
     * A public key imported to seal to, or null when there is none.
     *
     * <p>A damaged import is refused rather than reported as "none": quietly
     * sealing to this device's own key when the person asked for another one is
     * the kind of mistake they would only find out about later.
     */
    KemPublicKey importedSealingKey() throws StoreException {
        File file = sealingKeyFile();
        if (!file.isFile()) {
            return null;
        }
        try {
            return KeyFile.importPublicKey(read(file));
        } catch (Exception e) {
            throw new StoreException(
                    "the public key imported on this device cannot be read (" + e.getMessage()
                            + "); import it again, or seal to your own key",
                    e);
        }
    }

    void saveSealingKey(KemPublicKey publicKey) throws StoreException {
        try {
            write(sealingKeyFile(), publicKey.encoded());
        } catch (Exception e) {
            throw new StoreException("the public key could not be saved: " + e.getMessage(), e);
        }
    }

    void clearSealingKey() {
        //noinspection ResultOfMethodCallIgnored
        sealingKeyFile().delete();
    }

    private File keyFile() {
        return new File(context.getFilesDir(), KEY_FILE);
    }

    private File sealingKeyFile() {
        return new File(context.getFilesDir(), SEALING_KEY_FILE);
    }

    private byte[] wrap(byte[] plaintext) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, wrappingKey());
        byte[] iv = cipher.getIV();
        byte[] sealed = cipher.doFinal(plaintext);
        byte[] out = new byte[iv.length + sealed.length];
        System.arraycopy(iv, 0, out, 0, iv.length);
        System.arraycopy(sealed, 0, out, iv.length, sealed.length);
        return out;
    }

    private byte[] unwrap(byte[] wrapped) throws Exception {
        if (wrapped.length <= IV_BYTES) {
            throw new IOException("the key file is shorter than its own nonce");
        }
        byte[] iv = new byte[IV_BYTES];
        System.arraycopy(wrapped, 0, iv, 0, IV_BYTES);
        byte[] sealed = new byte[wrapped.length - IV_BYTES];
        System.arraycopy(wrapped, IV_BYTES, sealed, 0, sealed.length);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, wrappingKey(), new GCMParameterSpec(TAG_BITS, iv));
        return cipher.doFinal(sealed);
    }

    private SecretKey wrappingKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
        keyStore.load(null);
        if (keyStore.containsAlias(WRAP_ALIAS)) {
            KeyStore.Entry entry = keyStore.getEntry(WRAP_ALIAS, null);
            if (entry instanceof KeyStore.SecretKeyEntry) {
                return ((KeyStore.SecretKeyEntry) entry).getSecretKey();
            }
        }
        KeyGenerator generator =
                KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(
                        WRAP_ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .build());
        return generator.generateKey();
    }

    private static void write(File file, byte[] data) throws IOException {
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(data);
            out.getFD().sync();
        }
    }

    private static byte[] read(File file) throws IOException {
        try (FileInputStream in = new FileInputStream(file)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream((int) Math.max(64, file.length()));
            byte[] buffer = new byte[8192];
            int count;
            while ((count = in.read(buffer)) > 0) {
                out.write(buffer, 0, count);
            }
            return out.toByteArray();
        }
    }
}
