// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault.core;

/**
 * A container or a key that cannot be sealed, parsed or opened.
 *
 * <p>One type for every refusal on this path on purpose, matching the reference
 * implementation: a caller that has to tell "wrong key" from "altered file" by
 * exception type will get it wrong, and both answers are the same answer, which
 * is that this container does not open.
 */
public class VaultException extends Exception {

    private static final long serialVersionUID = 1L;

    public VaultException(String message) {
        super(message);
    }

    public VaultException(String message, Throwable cause) {
        super(message, cause);
    }
}
