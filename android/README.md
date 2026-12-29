# XZprv Vault: the Android build

An Android app that seals a file to a hybrid X25519 + ML-KEM-768 key and opens it
again. It is the mobile half of the sealed container specified in
[xzprv-pq](https://github.com/amrhamdy3/xzprv-pq/blob/vault-ml-kem/docs/vault.md),
and it is a **second implementation** of that format, in Java, checked against the
Python reference in both directions.

It seals and opens files. It does not send, receive, sign, or hold funds, and it
has no network permission at all: the manifest asks for nothing, so the operating
system enforces that rather than a promise in a document.

## What it does

| screen | what happens |
| --- | --- |
| Your key | makes a hybrid keypair on the device; the secret half is stored wrapped by an AES-256-GCM key that lives in the Android keystore. The fingerprint (SHA-256 of the 1,230-byte composite public key, 16 groups of four hex characters) is shown so it can be compared out of band. |
| Seal a file | pick a file, pick where the container goes. The file is sealed as a `wallet` or a `backup`; the original is not modified. |
| Open a sealed file | pick a container sealed to this device's key; the file inside is written where you choose. |
| Read a container | no key needed: what the container is sealed to, whether it is a wallet or a backup, the size of the payload, and whether that recipient is this device's key. |
| Sealing key | seal to an imported public key instead of this device's own, for a key kept somewhere else. |

## Install the published APK

Every `android-v*` tag is built by `.github/workflows/android.yml`, and the signed
APK is attached to that tag's release:

    https://github.com/amrhamdy3/XZprv/releases/tag/android-v0.1.1

Download `xzprv-vault-<version>.apk`, open it on the phone, and allow installing
from this source when Android asks. Android 8.0 or newer. The asset is signed in
the run that built it: with a key generated there and discarded with it unless the
repository has a keystore in its secrets, so read the `signing` note on the
release before assuming a later build can update this one in place. The release
also carries the APK's `.sha256` and its signing certificate.

What to do once it is installed: [docs/android-on-a-phone.md](../docs/android-on-a-phone.md).

## Build

Needs a JDK 17 and an Android SDK with `platforms;android-34` and
`build-tools;34.0.0`.

```sh
cd android
./gradlew assembleRelease        # or: gradle assembleRelease
```

The output is `app/build/outputs/apk/release/app-release-unsigned.apk`
(`versionName` 0.1.0, `versionCode` 1). Release builds are unsigned on purpose:
F-Droid signs what it builds.

One dependency, `org.bouncycastle:bcprov-jdk18on:1.81`, which supplies X25519 and
ML-KEM-768. AES-256-GCM, HMAC-SHA256 and SHA-256 come from the platform. No
AndroidX, no analytics, no advertising, no network permission.

## Tests

```sh
cd android
./gradlew test                   # the JVM suite: 36 tests
./gradlew testDebugUnitTest --tests '*ScreenshotTest*'   # renders the screens
```

The suite is the point of the design. All cryptography and all parsing live in
`app/src/main/java/io/github/amrhamdy3/xzprv/vault/core`, which imports nothing
from Android, so it runs on a plain JVM. `VaultInteropTest` opens containers the
reference implementation sealed, and writes out containers it sealed itself for
the reference to open:

```sh
export XZPRV_PQ_PATH=/path/to/xzprv-pq     # the vault-ml-kem branch
python3 scripts/make_interop_vectors.py    # reference -> app/src/test/resources/interop-vectors.txt
./gradlew test                             # the app opens them
python3 scripts/check_java_containers.py build/java-sealed.txt   # the reference opens what the app sealed
```

The tests cover: five containers sealed by the reference (empty, 1 byte, 1 KiB,
4 KiB, a wallet and a backup), the header read without a key, the
harvest-now-decrypt-later case (a classical half rewritten with a key the attacker
holds is refused), every truncation point, a flipped ciphertext, tag, nonce and
header byte, a relabelled kind, a wrong recipient key, a wallet container opened
as a backup, unknown version, kind, KDF and AEAD identifiers, the component
lengths, the composite encoding's version, type, algorithm and length checks,
RFC 5869 test case 1 for HKDF, and the app's own key-file format.

## Layout

```
android/
  app/src/main/java/io/github/amrhamdy3/xzprv/vault/
    MainActivity.java        one screen; collects files and shows results
    VaultStore.java          the key on this device, wrapped by the Android keystore
    core/                    no Android imports, tested on the JVM
      Vault.java             seal, open, parse the header
      HybridKem.java         X25519 + ML-KEM-768 and the transcript hash
      Composite.java         the canonical composite encodings
      Hkdf.java              HKDF-SHA256
      KeyFile.java           this app's own key file and the public-key text form
  scripts/                   the two halves of the interop test
  fastlane/ (at the repo root)  the store metadata F-Droid reads
```

## Checking it on a phone

[docs/android-on-a-phone.md](../docs/android-on-a-phone.md) is the fifteen-minute
check a reviewer can run on a real phone, including the one that matters: a
container sealed to another key is refused, using the public key in
`android/samples/not-my-key.public.txt` whose secret half was thrown away.

## What is not verified

- **The app has not been run on a phone.** The machine that built it has no
  emulator either: the emulator refuses to start there at all, because that
  machine has one CPU core and the AVD asks for two. What is verified is the APK
  itself (`aapt2 dump badging`, no permissions, a valid v2/v3 signature when
  signed, zipaligned) and the code that does the work (36 JVM tests, including
  both interop directions). The Activity is inflated and laid out by the real
  framework under Robolectric, so its layout runs; the keystore path, the file
  pickers and a real launch are what have not been exercised.
- **The emulator check exists and has not run yet.** `.github/workflows/android.yml`
  installs the APK on an emulator on every `android-v*` tag and drives the first
  screen (`android/scripts/smoke-on-emulator.sh`), keeping the screenshots as a
  run artifact. That job has never run: it needs a push to this repository, and
  this tag was cut before the workflow existed. Its first green run is the first
  time anything here has run on a device, and `docs/android-on-a-phone.md` is
  still the check on a real handset.
- **The store screenshots are framework renders, not photographs.** There is no
  device and no emulator, so `ScreenshotTest` renders the real view hierarchy
  with the real Android framework on a JVM (Robolectric, native graphics) and
  writes PNGs. They are what the app draws, produced by the same code that runs
  on the phone, but they are not a capture from a handset and nothing claims they
  are. A mockup would have been the first untrue thing in the listing; a render
  of the real hierarchy is the closest honest thing available here.
