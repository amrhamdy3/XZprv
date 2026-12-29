# Checking the Android app on a real phone

Fifteen minutes, one phone, and the check that matters: a container sealed to a
different key is refused, by the phone, in front of you.

This exists because the app was built on a machine with no emulator and no
device. The APK is verified and the code that does the work is tested on a JVM
against the reference implementation, but nobody has held the app in a hand yet.
This page is how that changes without anybody buying hardware.

## 1. Get an APK you can install

Take the signed one from the release for the tag:
<https://github.com/amrhamdy3/XZprv/releases/tag/android-v0.1.1>. Download
`xzprv-vault-0.1.1.apk` straight to the phone, open it, and allow installing from
this source when Android asks. That APK was built and signed by the workflow from
the tag, and the release carries its checksum.

If you would rather build it yourself, the build in `android/` produces an
**unsigned** release APK on purpose, because F-Droid signs what it builds.
Android will not install an unsigned one, so sign it yourself with any key you
like:

```sh
cd android
./gradlew assembleRelease
keytool -genkeypair -keystore /tmp/try.jks -alias try -keyalg RSA -keysize 2048 \
        -validity 365 -dname "CN=try" -storepass trytry -keypass trytry
$ANDROID_HOME/build-tools/34.0.0/apksigner sign --ks /tmp/try.jks \
        --ks-pass pass:trytry --key-pass pass:trytry \
        --out /tmp/xzprv-vault.apk \
        app/build/outputs/apk/release/app-release-unsigned.apk
adb install -r /tmp/xzprv-vault.apk
```

A build published by F-Droid is already signed; install that one instead if you
have it. Android 8.0 or newer.

## 2. Make a key and seal something

1. Open **XZprv Vault**. Tap **Create a key on this device**.
2. The fingerprint appears: sixteen groups of four hex characters. Write the
   first group down.
3. Put a small file on the phone (any file: a photo, a text file). Tap
   **Choose a file to seal**, pick it, then pick where the container goes.
4. The result line says `Sealed <n> bytes into a backup container of <n+2412>
   bytes.` That 2,412 is the format's fixed overhead, so the arithmetic is a
   free check that you sealed the file you meant to.
5. Tap **Choose a container to read** and pick the file you just wrote. It says
   `kind: backup`, `key agreement: X25519 + ML-KEM-768`, the payload size, and
   `sealed to:` with **your** fingerprint, then **Sealed to your key.** Reading
   needs no key: that is the point of it.
6. Tap **Choose a container to open**, pick the same container, and choose where
   the file inside should go. It says `Opened a backup container: <n> bytes
   written.` The file you get back should be byte for byte the file you sealed.

## 3. The check that matters: another key's container is refused

The app can seal to a public key you import, so you can produce a container that
is not yours without needing a second phone. The repository ships a public key
whose secret half was thrown away when it was made
(`android/samples/not-my-key.public.txt`), so nothing anywhere can open what is
sealed to it. That is what makes it a fair test.

1. Copy `android/samples/not-my-key.public.txt` to the phone (email it to
   yourself, or `adb push` it, or download it from the repository).
2. In the app, under **Sealing key**, tap **Import a public key to seal to** and
   pick that file. The note changes to say files are sealed to an imported key,
   and shows a different fingerprint.
3. Seal a file again. The result line is the same, but this container is sealed
   to the other key.
4. Tap **Choose a container to read** and pick it. It now says **Sealed to a
   different key.** and shows the imported fingerprint, not yours.
5. Tap **Choose a container to open** and pick it. The app refuses, and the
   refusal is the whole point:

   > this container is sealed to a different recipient key

   Nothing is written. The file picker for the destination never opens.

That refusal is the same one the JVM suite drives (`VaultTest`,
`aContainerSealedToAnotherKeyIsRefused`), the same rule the reference
implementation enforces, and the reason a container is worth anything: a file
someone hands you cannot be opened by a key it was not sealed to.

6. Tap **Seal to your own key again** to put the app back.

## What a pass means, and what it does not

A pass means the app installs, makes a key, seals, reads a header without a key,
opens its own container, and refuses a container sealed to another key, on the
phone in your hand. That closes the "never run on a device" gap.

It does not mean the app has been audited, that the format is sound, or that the
cryptography is right beyond the conformance tests in `android/app/src/test`.
Those are separate claims and this page makes none of them.

## If something fails

The most useful thing you can send back is the exact line the app showed, and
what you did just before it. `adb logcat -s AndroidRuntime` catches a crash.
