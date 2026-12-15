// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/**
 * Standard base64 with padding, written here because java.util.Base64 is only
 * available from Android 8 and android.util.Base64 would drag the Android
 * framework into code that has to be testable on a plain JVM.
 */
public final class Base64Text {

    private static final char[] ALPHABET =
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/".toCharArray();
    private static final int[] REVERSE = new int[128];

    static {
        java.util.Arrays.fill(REVERSE, -1);
        for (int i = 0; i < ALPHABET.length; i++) {
            REVERSE[ALPHABET[i]] = i;
        }
    }

    private Base64Text() {
    }

    public static String encode(byte[] data) {
        StringBuilder out = new StringBuilder(((data.length + 2) / 3) * 4);
        int i = 0;
        while (i + 2 < data.length) {
            int value = ((data[i] & 0xff) << 16) | ((data[i + 1] & 0xff) << 8) | (data[i + 2] & 0xff);
            out.append(ALPHABET[(value >>> 18) & 0x3f]);
            out.append(ALPHABET[(value >>> 12) & 0x3f]);
            out.append(ALPHABET[(value >>> 6) & 0x3f]);
            out.append(ALPHABET[value & 0x3f]);
            i += 3;
        }
        int remaining = data.length - i;
        if (remaining == 1) {
            int value = (data[i] & 0xff) << 16;
            out.append(ALPHABET[(value >>> 18) & 0x3f]);
            out.append(ALPHABET[(value >>> 12) & 0x3f]);
            out.append("==");
        } else if (remaining == 2) {
            int value = ((data[i] & 0xff) << 16) | ((data[i + 1] & 0xff) << 8);
            out.append(ALPHABET[(value >>> 18) & 0x3f]);
            out.append(ALPHABET[(value >>> 12) & 0x3f]);
            out.append(ALPHABET[(value >>> 6) & 0x3f]);
            out.append('=');
        }
        return out.toString();
    }

    public static byte[] decode(String text) {
        StringBuilder cleaned = new StringBuilder(text.length());
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == ' ' || c == '\n' || c == '\r' || c == '\t') {
                continue;
            }
            cleaned.append(c);
        }
        String value = cleaned.toString();
        if (value.isEmpty() || value.length() % 4 != 0) {
            throw new IllegalArgumentException("that is not base64 with padding");
        }
        int padding = 0;
        if (value.endsWith("==")) {
            padding = 2;
        } else if (value.endsWith("=")) {
            padding = 1;
        }
        byte[] out = new byte[value.length() / 4 * 3 - padding];
        int position = 0;
        for (int i = 0; i < value.length(); i += 4) {
            int chunk = 0;
            for (int j = 0; j < 4; j++) {
                char c = value.charAt(i + j);
                int digit;
                if (c == '=') {
                    digit = 0;
                } else {
                    digit = c < 128 ? REVERSE[c] : -1;
                    if (digit < 0) {
                        throw new IllegalArgumentException(
                                "that is not base64: it contains '" + c + "'");
                    }
                }
                chunk = (chunk << 6) | digit;
            }
            if (position < out.length) {
                out[position++] = (byte) ((chunk >>> 16) & 0xff);
            }
            if (position < out.length) {
                out[position++] = (byte) ((chunk >>> 8) & 0xff);
            }
            if (position < out.length) {
                out[position++] = (byte) (chunk & 0xff);
            }
        }
        return out;
    }
}
