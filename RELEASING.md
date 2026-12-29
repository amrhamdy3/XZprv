# Releasing XZprv

XZprv is a test-only prototype. A release is a tag, a wheel, a source archive
and a checksum file, built by CI from a tree that has already passed its own
gate. Nothing here is production software and the release notes say so.

## What a release is

- a git tag named `v<version>` on `main`;
- `xzprv-<version>-py3-none-any.whl`, the installable artifact;
- `xzprv-<version>.tar.gz`, the source archive;
- `SHA256SUMS.txt`, the checksums of both, attached to the same release.

No signing key is used and none belongs in this repository. The only credential
involved is the token GitHub gives a workflow for its own repository, which
cannot be read from the repository and is not stored anywhere.

## Cutting a release

1. Bump `version` in `pyproject.toml` and commit it to `main`.
2. Wait for CI on that commit to be green: the offline test suite, `make
   security`, and `python3 -m xzprv acceptance`. The release workflow runs the
   same three commands again and refuses to publish if any of them fails.
3. Tag and push the tag:

   ```sh
   git tag v0.1.0
   git push origin v0.1.0
   ```

4. The `release` workflow builds, checksums and publishes. Its run appears under
   the repository's Actions tab; the release appears under Releases. If a
   release for the tag already exists, the workflow uploads the built artifacts
   to it instead of failing on a duplicate; v0.2.0 was published by hand from
   the release form, so its artifacts are the two source archives GitHub
   generates for the tag, checksummed in the release notes.

## Releasing the Android app

The Android app has its own tag prefix and its own workflow, because its version
moves on its own: `android-v<version>`, cut from the `android-vault` branch.
Pushing that tag runs `.github/workflows/android.yml`, which:

1. runs the JVM suite in `android/` and refuses to package a tree that fails it;
2. builds `assembleRelease`, which is unsigned on purpose, and signs the APK in
   the run;
3. checks with `aapt2` that the package name, the version and the launchable
   activity are what the app claims, and fails if the APK asks for any
   permission, because the app says it asks for none;
4. attaches `xzprv-vault-<version>.apk`, its `.sha256` and its signing
   certificate to the release for that tag, creating the release if the tag has
   none;
5. in a second job, installs the APK on an emulator, opens it, creates a key on
   the device and keeps the screenshots, the UI dump and logcat as run artifacts.

Step 5 is the "it runs" check. It is a separate job from the one that publishes,
so a red run there does not hide the APK: it means the APK did not survive the
check, and the run says why.

The workflow needs no secret. Without one it generates a signing key in the run
and discards it with the runner: the APK installs, but a later build cannot
update it in place. `ANDROID_KEYSTORE_BASE64` (a base64 JKS) and
`ANDROID_KEYSTORE_PASSWORD` as repository secrets make the signature stable.
F-Droid still signs what it builds.

The APK is not committed: `.gitignore` keeps `*.apk` out, so the asset on the
release is the only published copy.

## Verifying a release

```sh
sha256sum -c SHA256SUMS.txt
python3 -m pip install xzprv-0.1.0-py3-none-any.whl
python3 -m xzprv acceptance
```

The install needs Python 3.10 or newer and nothing else. The acceptance command
exits 0 with the native engines reporting unavailable unless a Monero binary and
a ZEC engine are configured; that is the expected result on a machine with
neither, and it is what CI checks.

## What a release does not mean

- It is not a wallet. There is no signing, no broadcasting, no mainnet and no
  real funds anywhere in it.
- It is not audited, and the ZEC adapter is proven for offline address
  derivation on testnet only, with public test vectors.
- It carries no support promise and no compatibility promise.

If you are looking for software to hold coins, this is the wrong artifact and
`README.md` says why.
