// Copyright (c) 2026 Amr Hamdy
// SPDX-License-Identifier: MIT

package io.github.amrhamdy3.xzprv.vault;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.database.Cursor;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.SecureRandom;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import io.github.amrhamdy3.xzprv.vault.core.Header;
import io.github.amrhamdy3.xzprv.vault.core.KemKeyPair;
import io.github.amrhamdy3.xzprv.vault.core.KemPublicKey;
import io.github.amrhamdy3.xzprv.vault.core.KeyFile;
import io.github.amrhamdy3.xzprv.vault.core.Vault;
import io.github.amrhamdy3.xzprv.vault.core.VaultException;

/**
 * One screen: a key, and the three things a sealed container can be used for.
 *
 * <p>All the cryptography and all the parsing live in {@code
 * io.github.amrhamdy3.xzprv.vault.core}, which imports nothing from Android and
 * is tested on a plain JVM against the reference implementation. This class
 * collects a file, hands the bytes over, and shows what came back. That split is
 * deliberate: the part that can be wrong in a way nobody notices is the part
 * that is tested without a phone.
 */
public class MainActivity extends Activity {

    private static final int PICK_SEAL_INPUT = 1;
    private static final int PICK_SEAL_OUTPUT = 2;
    private static final int PICK_OPEN_INPUT = 3;
    private static final int PICK_OPEN_OUTPUT = 4;
    private static final int PICK_READ_INPUT = 5;
    private static final int PICK_KEY_OUTPUT = 6;
    private static final int PICK_KEY_INPUT = 7;

    private static final long MAX_BYTES = 64L * 1024 * 1024;

    private static final int COLOR_TEXT = 0xFFE6EDF3;
    private static final int COLOR_DIM = 0xFF9AA7B4;
    private static final int COLOR_ACCENT = 0xFF7AD3A4;
    private static final int COLOR_ERROR = 0xFFFF7B72;

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SecureRandom random = new SecureRandom();

    private VaultStore store;

    private TextView result;
    private TextView fingerprint;
    private TextView fingerprintLabel;
    private TextView sealingKeyNote;
    private RadioGroup kindGroup;
    private RadioButton kindWallet;
    private Button createKey;
    private Button replaceKey;
    private Button shareKey;
    private Button sealButton;
    private Button openButton;
    private Button readButton;
    private Button importKey;
    private Button useOwnKey;

    private byte[] pendingBytes;
    private String pendingName;
    private int pendingKind = Vault.KIND_BACKUP;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        store = new VaultStore(this);
        setContentView(buildView());
        refreshKeyState();
    }

    @Override
    protected void onDestroy() {
        worker.shutdownNow();
        super.onDestroy();
    }

    // ---------------------------------------------------------------- the view

    private View buildView() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF0D1117);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = dp(20);
        root.setPadding(pad, dp(28), pad, dp(28));
        scroll.addView(root, new ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));

        TextView title = text(getString(R.string.app_name), 26, COLOR_TEXT, Typeface.BOLD);
        root.addView(title);
        root.addView(text(getString(R.string.tagline), 14, COLOR_DIM, Typeface.NORMAL));

        result = text("", 14, COLOR_ACCENT, Typeface.NORMAL);
        result.setPadding(0, dp(16), 0, 0);
        result.setVisibility(View.GONE);
        result.setTextIsSelectable(true);
        root.addView(result);

        // Your key
        root.addView(section(R.string.section_key));
        root.addView(text(getString(R.string.no_key), 14, COLOR_TEXT, Typeface.NORMAL));
        fingerprintLabel = text(getString(R.string.fingerprint_label), 13, COLOR_DIM,
                Typeface.NORMAL);
        fingerprintLabel.setPadding(0, dp(14), 0, dp(4));
        root.addView(fingerprintLabel);
        fingerprint = text("", 13, COLOR_ACCENT, Typeface.MONOSPACE);
        fingerprint.setTextIsSelectable(true);
        root.addView(fingerprint);
        createKey = button(R.string.create_key, this::onCreateKey);
        root.addView(createKey);
        replaceKey = button(R.string.replace_key, this::onReplaceKey);
        root.addView(replaceKey);
        shareKey = button(R.string.share_public_key, this::onSharePublicKey);
        root.addView(shareKey);

        // Seal
        root.addView(section(R.string.section_seal));
        root.addView(text(getString(R.string.seal_explanation), 14, COLOR_TEXT, Typeface.NORMAL));
        root.addView(text(getString(R.string.kind_label), 13, COLOR_DIM, Typeface.NORMAL));
        kindGroup = new RadioGroup(this);
        kindGroup.setOrientation(RadioGroup.VERTICAL);
        RadioButton backup = radio(R.string.kind_backup, true);
        kindWallet = radio(R.string.kind_wallet, false);
        kindGroup.addView(backup);
        kindGroup.addView(kindWallet);
        root.addView(kindGroup);
        sealButton = button(R.string.seal_button, this::onSeal);
        root.addView(sealButton);

        // Open
        root.addView(section(R.string.section_open));
        root.addView(text(getString(R.string.open_explanation), 14, COLOR_TEXT, Typeface.NORMAL));
        openButton = button(R.string.open_button, this::onOpen);
        root.addView(openButton);

        // Read
        root.addView(section(R.string.section_read));
        root.addView(text(getString(R.string.read_explanation), 14, COLOR_TEXT, Typeface.NORMAL));
        readButton = button(R.string.read_button, this::onRead);
        root.addView(readButton);

        // Sealing key
        root.addView(section(R.string.section_sealing_key));
        sealingKeyNote = text("", 14, COLOR_TEXT, Typeface.NORMAL);
        root.addView(sealingKeyNote);
        importKey = button(R.string.import_public_key, this::onImportSealingKey);
        root.addView(importKey);
        useOwnKey = button(R.string.use_own_key, this::onUseOwnKey);
        root.addView(useOwnKey);

        // About
        root.addView(section(R.string.section_about));
        root.addView(text(aboutText(), 13, COLOR_DIM, Typeface.NORMAL));
        TextView experimental = text(getString(R.string.experimental), 13, COLOR_DIM,
                Typeface.NORMAL);
        experimental.setPadding(0, dp(10), 0, 0);
        root.addView(experimental);

        return scroll;
    }

    private String aboutText() {
        String version = "?";
        long code = 0;
        try {
            android.content.pm.PackageInfo info =
                    getPackageManager().getPackageInfo(getPackageName(), 0);
            version = info.versionName;
            code = info.versionCode;
        } catch (Exception ignored) {
            // The about text is not worth failing over.
        }
        return getString(R.string.about_text, version, code);
    }

    private TextView text(String value, int sizeSp, int color, int style) {
        return text(value, sizeSp, color, Typeface.create("sans-serif", style));
    }

    private TextView text(String value, int sizeSp, int color, Typeface typeface) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, sizeSp);
        view.setTextColor(color);
        view.setTypeface(typeface);
        view.setLineSpacing(dp(3), 1f);
        return view;
    }

    private TextView section(int titleResource) {
        TextView view = text(getString(titleResource), 17, COLOR_TEXT, Typeface.BOLD);
        view.setPadding(0, dp(30), 0, dp(8));
        return view;
    }

    private RadioButton radio(int textResource, boolean checked) {
        RadioButton view = new RadioButton(this);
        view.setId(View.generateViewId());
        view.setText(textResource);
        view.setChecked(checked);
        view.setTextColor(COLOR_TEXT);
        view.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        return view;
    }

    private Button button(int textResource, Runnable action) {
        Button view = new Button(this);
        view.setText(textResource);
        view.setAllCaps(false);
        view.setTextColor(COLOR_ACCENT);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        params.topMargin = dp(10);
        view.setLayoutParams(params);
        view.setOnClickListener(v -> action.run());
        return view;
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    // ------------------------------------------------------------------- state

    private void refreshKeyState() {
        boolean hasKey = store.hasIdentity();
        String shown = "";
        if (hasKey) {
            try {
                shown = store.identity().publicKey().fingerprint();
            } catch (VaultStore.StoreException e) {
                showError(e.getMessage());
            }
        }
        fingerprint.setText(shown);
        fingerprint.setVisibility(hasKey ? View.VISIBLE : View.GONE);
        fingerprintLabel.setVisibility(hasKey ? View.VISIBLE : View.GONE);
        createKey.setVisibility(hasKey ? View.GONE : View.VISIBLE);
        replaceKey.setVisibility(hasKey ? View.VISIBLE : View.GONE);
        shareKey.setVisibility(hasKey ? View.VISIBLE : View.GONE);

        KemPublicKey imported = null;
        try {
            imported = store.importedSealingKey();
        } catch (VaultStore.StoreException e) {
            showError(e.getMessage());
        }
        if (imported == null) {
            sealingKeyNote.setText(R.string.sealing_key_own);
            useOwnKey.setVisibility(View.GONE);
        } else {
            sealingKeyNote.setText(getString(R.string.sealing_key_imported)
                    + "\n" + imported.fingerprint());
            useOwnKey.setVisibility(View.VISIBLE);
        }
        sealButton.setEnabled(hasKey || imported != null);
        openButton.setEnabled(hasKey);
    }

    private void setBusy(boolean busy) {
        for (Button button : new Button[] {
            createKey, replaceKey, shareKey, sealButton, openButton, readButton, importKey, useOwnKey
        }) {
            button.setEnabled(!busy);
        }
        if (busy) {
            result.setTextColor(COLOR_DIM);
            result.setText(R.string.working);
            result.setVisibility(View.VISIBLE);
        } else {
            refreshKeyState();
        }
    }

    private void showResult(String message) {
        result.setTextColor(COLOR_ACCENT);
        result.setText(message);
        result.setVisibility(View.VISIBLE);
    }

    private void showError(String message) {
        result.setTextColor(COLOR_ERROR);
        result.setText(message);
        result.setVisibility(View.VISIBLE);
    }

    // ----------------------------------------------------------------- actions

    private void onCreateKey() {
        run(() -> {
            KemKeyPair keyPair = store.createIdentity();
            return getString(R.string.key_created) + "\n\n" + keyPair.publicKey().fingerprint();
        });
    }

    private void onReplaceKey() {
        new AlertDialog.Builder(this)
                .setTitle(R.string.replace_key_question)
                .setMessage(R.string.replace_key_warning)
                .setNegativeButton(R.string.keep, null)
                .setPositiveButton(R.string.replace, (dialog, which) -> onCreateKey())
                .show();
    }

    private void onSharePublicKey() {
        run(() -> {
            String text = KeyFile.exportPublicKey(store.identity().publicKey());
            pendingBytes = text.getBytes("UTF-8");
            main.post(() -> {
                setBusy(false);
                Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("text/plain")
                        .putExtra(Intent.EXTRA_TITLE, "xzprv-vault-public-key.txt");
                startActivityForResult(intent, PICK_KEY_OUTPUT);
            });
            return null;
        });
    }

    private void onImportSealingKey() {
        startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*"),
                PICK_KEY_INPUT);
    }

    private void onUseOwnKey() {
        store.clearSealingKey();
        showResult(getString(R.string.own_key_again));
        refreshKeyState();
    }

    private void onSeal() {
        pendingKind = kindGroup.getCheckedRadioButtonId() == kindWallet.getId()
                ? Vault.KIND_WALLET
                : Vault.KIND_BACKUP;
        if (!store.hasIdentity() && !store.hasImportedSealingKey()) {
            showError(getString(R.string.no_key_yet));
            return;
        }
        startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*"),
                PICK_SEAL_INPUT);
    }

    private void onOpen() {
        if (!store.hasIdentity()) {
            showError(getString(R.string.no_key_yet));
            return;
        }
        startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*"),
                PICK_OPEN_INPUT);
    }

    private void onRead() {
        startActivityForResult(
                new Intent(Intent.ACTION_OPEN_DOCUMENT)
                        .addCategory(Intent.CATEGORY_OPENABLE)
                        .setType("*/*"),
                PICK_READ_INPUT);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (resultCode != RESULT_OK || data == null || data.getData() == null) {
            if (requestCode != PICK_KEY_OUTPUT) {
                showResult(getString(R.string.cancelled));
            }
            return;
        }
        Uri uri = data.getData();
        switch (requestCode) {
            case PICK_SEAL_INPUT:
                pickInput(uri, PICK_SEAL_OUTPUT);
                break;
            case PICK_OPEN_INPUT:
                pickInput(uri, PICK_OPEN_OUTPUT);
                break;
            case PICK_READ_INPUT:
                readContainer(uri);
                break;
            case PICK_KEY_INPUT:
                importSealingKey(uri);
                break;
            case PICK_SEAL_OUTPUT:
                writeSealed(uri);
                break;
            case PICK_OPEN_OUTPUT:
                writeOpened(uri);
                break;
            case PICK_KEY_OUTPUT:
                writePublicKey(uri);
                break;
            default:
                break;
        }
    }

    private void pickInput(Uri uri, int nextRequest) {
        String name = displayName(uri);
        pendingName = name == null ? "file" : name;
        setBusy(true);
        worker.execute(() -> {
            try {
                byte[] bytes = readAll(uri);
                pendingBytes = bytes;
                main.post(() -> {
                    setBusy(false);
                    String suggested = nextRequest == PICK_SEAL_OUTPUT
                            ? suggestName(pendingName, ".xzpq")
                            : suggestName(pendingName, ".unsealed");
                    Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                            .addCategory(Intent.CATEGORY_OPENABLE)
                            .setType("application/octet-stream")
                            .putExtra(Intent.EXTRA_TITLE, suggested);
                    startActivityForResult(intent, nextRequest);
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private void writeSealed(Uri uri) {
        byte[] plaintext = pendingBytes;
        int kind = pendingKind;
        if (plaintext == null) {
            showError(getString(R.string.cancelled));
            return;
        }
        setBusy(true);
        worker.execute(() -> {
            try {
                KemPublicKey recipient = sealingKey();
                byte[] container = Vault.seal(plaintext, recipient, kind, random);
                write(uri, container);
                pendingBytes = null;
                String message = getString(
                        R.string.sealed_ok,
                        plaintext.length,
                        Vault.kindName(kind),
                        container.length);
                main.post(() -> {
                    setBusy(false);
                    showResult(message);
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private void writeOpened(Uri uri) {
        byte[] container = pendingBytes;
        if (container == null) {
            showError(getString(R.string.cancelled));
            return;
        }
        setBusy(true);
        worker.execute(() -> {
            try {
                Header header = Vault.parseHeader(container);
                byte[] plaintext = Vault.open(container, store.identity().secretKey(), null);
                write(uri, plaintext);
                pendingBytes = null;
                String message = getString(R.string.opened_ok, header.kindName(), plaintext.length);
                main.post(() -> {
                    setBusy(false);
                    showResult(message);
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private void readContainer(Uri uri) {
        setBusy(true);
        worker.execute(() -> {
            try {
                byte[] container = readAll(uri);
                Header header = Vault.parseHeader(container);
                StringBuilder out = new StringBuilder();
                out.append(getString(R.string.read_result_title)).append('\n');
                for (String line : Vault.describe(container)) {
                    out.append(line).append('\n');
                }
                if (store.hasIdentity()) {
                    boolean mine = TextUtils.equals(
                            header.recipient().fingerprint(),
                            store.identity().publicKey().fingerprint());
                    out.append(mine
                            ? getString(R.string.sealed_to_you)
                            : getString(R.string.sealed_to_other));
                }
                main.post(() -> {
                    setBusy(false);
                    showResult(out.toString());
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private void importSealingKey(Uri uri) {
        setBusy(true);
        worker.execute(() -> {
            try {
                KemPublicKey publicKey = KeyFile.importPublicKey(readAll(uri));
                store.saveSealingKey(publicKey);
                String message = getString(R.string.imported_key_ok, publicKey.fingerprint());
                main.post(() -> {
                    setBusy(false);
                    showResult(message);
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private void writePublicKey(Uri uri) {
        byte[] bytes = pendingBytes;
        if (bytes == null) {
            return;
        }
        worker.execute(() -> {
            try {
                write(uri, bytes);
                pendingBytes = null;
                main.post(() -> showResult(getString(R.string.share_public_key)));
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    // ----------------------------------------------------------------- helpers

    private KemPublicKey sealingKey() throws VaultStore.StoreException {
        KemPublicKey imported = store.importedSealingKey();
        return imported != null ? imported : store.identity().publicKey();
    }

    private void fail(Exception e) {
        String message = e.getMessage();
        if (e instanceof VaultException || e instanceof VaultStore.StoreException) {
            // The message is already the refusal a person can act on.
        } else if (e instanceof IOException) {
            message = "the file could not be read or written: " + message;
        } else if (message == null || message.isEmpty()) {
            message = e.getClass().getSimpleName();
        }
        String shown = message;
        main.post(() -> {
            setBusy(false);
            showError(shown);
        });
    }

    private void run(Work work) {
        setBusy(true);
        worker.execute(() -> {
            try {
                String message = work.run();
                main.post(() -> {
                    setBusy(false);
                    if (message != null) {
                        showResult(message);
                    }
                });
            } catch (Exception e) {
                fail(e);
            }
        });
    }

    private interface Work {
        String run() throws Exception;
    }

    private byte[] readAll(Uri uri) throws IOException {
        InputStream in = getContentResolver().openInputStream(uri);
        if (in == null) {
            throw new IOException("the file could not be opened");
        }
        try {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[64 * 1024];
            long total = 0;
            int count;
            while ((count = in.read(buffer)) > 0) {
                total += count;
                if (total > MAX_BYTES) {
                    throw new IOException(
                            "that file is larger than the " + (MAX_BYTES / (1024 * 1024))
                                    + " MiB this build seals in one go");
                }
                out.write(buffer, 0, count);
            }
            return out.toByteArray();
        } finally {
            in.close();
        }
    }

    private void write(Uri uri, byte[] bytes) throws IOException {
        OutputStream out = getContentResolver().openOutputStream(uri, "wt");
        if (out == null) {
            throw new IOException("the destination could not be opened");
        }
        try {
            out.write(bytes);
            out.flush();
        } finally {
            out.close();
        }
    }

    private String displayName(Uri uri) {
        try (Cursor cursor = getContentResolver().query(uri, null, null, null, null)) {
            if (cursor != null && cursor.moveToFirst()) {
                int index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (index >= 0) {
                    return cursor.getString(index);
                }
            }
        } catch (Exception ignored) {
            // A picker that cannot name the file is not a reason to fail.
        }
        return null;
    }

    private static String suggestName(String name, String suffix) {
        String base = name == null || name.isEmpty() ? "file" : name;
        int dot = base.lastIndexOf('.');
        if (dot > 0 && base.length() - dot <= 12) {
            base = base.substring(0, dot);
        }
        return base + suffix;
    }
}
