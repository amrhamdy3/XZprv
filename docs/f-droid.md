# F-Droid readiness

Nothing has been submitted to F-Droid. This page is the gap list: what F-Droid
requires, what this repository has, and what still stops a submission.

Checked on 15 Dec 2026 against:

- <https://f-droid.org/en/docs/Inclusion_Policy/>
- <https://f-droid.org/en/docs/Submitting_to_F-Droid_Quick_Start_Guide/>
- <https://f-droid.org/en/docs/Build_Metadata_Reference/>

## The short answer

There is now an Android application: `android/`, application id
`io.github.amrhamdy3.xzprv.vault`, `versionName` 0.1.1, `versionCode` 2, built from
source by Gradle, and it produces a real APK. What it does is seal a file to a
hybrid X25519 + ML-KEM-768 key and open it again, which is the sealed container
specified in xzprv-pq and the second milestone of the CCS proposal.

It is not a wallet and the metadata no longer claims to be one. The draft that
described a wallet with no build behind it (`fdroid/me.xzprv.wallet.yml`) is
deleted; `fdroid/me.xzprv.vault.yml` replaces it and has a `Builds:` recipe that
runs.

## What F-Droid requires, and where we stand

| requirement | source | state |
| --- | --- | --- |
| an application to list, built from public source | Inclusion Policy, Build Transparency | **met**: `android/`, one Gradle project, APK produced from this branch |
| a FOSS licence in the repository | Inclusion Policy, Free Software Requirement | met: MIT, `LICENSE` |
| FOSS-only dependencies and build toolchain | Inclusion Policy | met: one dependency, `org.bouncycastle:bcprov-jdk18on:1.81` (MIT), AGP and the Android SDK are the standard toolchain |
| no proprietary analytics, tracking or ad SDKs | Inclusion Policy | met: nothing of the kind is present |
| the published binary really is built from that source | Inclusion Policy, Build Transparency | the recipe in `fdroid/me.xzprv.vault.yml` builds this tree; no prebuilt binary is committed |
| `versionName` and `versionCode` in the manifest, one tag per released version | Quick Start, upstream metadata | **met**: `versionName` 0.1.1 and `versionCode` 2 in `android/app/build.gradle`, and `android-v0.1.1` tags this tree; that tag's release carries the signed APK the `android` workflow built from it |
| upstream Fastlane metadata: `short_description.txt` under 80 characters with no trailing dot, `full_description.txt`, `images/icon.png`, two or more `phoneScreenshots`, and `changelogs/<versionCode>.txt` under 500 characters | Quick Start, upstream metadata | **partly met**: `fastlane/metadata/android/en-US/` has the title, the short description (67 characters), the full description, the changelog for version code 1. **Missing: `images/icon.png` and the screenshots** |
| a `metadata/<appid>.yml` in fdroiddata with a `Builds:` entry and a working build recipe | Build Metadata Reference | draft in `fdroid/me.xzprv.vault.yml`, with the recipe that was run |
| an application id that does not duplicate another domain's | Inclusion Policy, Security and Legal | `io.github.amrhamdy3.xzprv.vault`, grounded in the GitHub account that owns the source, not in a domain this project does not hold |
| functional, useful to end users, implements what it describes; demos excluded | Inclusion Policy, Quality Control | **the claim that needs a reviewer's judgement**: the app does what its description says, and the description says only that. Whether sealing a backup to a post-quantum hybrid key counts as useful enough is F-Droid's call, not ours |
| actively maintained | Inclusion Policy, Quality Control | the project has been public and active since November; **this Android app has existed since 15 Dec 2026**, and the policy asks for three months in public unless the author maintains other F-Droid apps or the app has users. This is a real blocker today |
| no downloading of executables without opt-in consent | Inclusion Policy | met: the app downloads nothing and has no network permission |
| donation links verified by upstream | Inclusion Policy | not applicable: the app lists no donation link |

## What still blocks a submission

1. **Screenshots.** F-Droid asks for at least two phone screenshots. There is no
   device and no emulator with hardware acceleration on the machine that built
   this, so the two in `fastlane/.../phoneScreenshots/` are **renders of the real
   view hierarchy by the real Android framework on a JVM** (`ScreenshotTest`,
   Robolectric in native graphics mode), not captures from a handset. They show
   what the app draws; they are not evidence that it runs on a phone, and they
   should be replaced by real captures once somebody runs
   `docs/android-on-a-phone.md`.
2. **The app has not been run on a device.** The APK is verified (manifest,
   version fields, no permissions, signature, alignment) and the code that does
   the work is tested on a JVM against the reference implementation in both
   directions, but the Activity, the file pickers and the Android keystore path
   have not been exercised. F-Droid reviewers run what they build, and a crash on
   first launch is the kind of thing that gets a merge request closed.
   `docs/android-on-a-phone.md` is the fifteen-minute check that closes this
   without an emulator: it ends with a container sealed to another key being
   refused, on the phone. The `android` workflow now installs the APK on an
   emulator on every tag and drives its first screen
   (`android/scripts/smoke-on-emulator.sh`); that job's first green run is the
   first time this app has run on a device, and until then this item stands.
3. **A tag.** Met: `android-v0.1.1` is a tag on this tree, and the `android`
   workflow builds the APK from the tag and attaches it to that tag's release, so
   the commit F-Droid would build is also the commit a person can download.
4. **The three-month rule.** See the table above. The strongest answer is a
   running build with users, not an argument.
5. **`images/icon.png`.** The icon exists as an adaptive vector in the app; the
   512×512 PNG the listing wants has to be rendered from it and checked by eye.

## The metadata draft

`fdroid/me.xzprv.vault.yml` is the metadata file in the shape fdroiddata expects.
The `Builds:` entry names the commit, the subdirectory, the Gradle task and the
APK path, and it was run: `gradle assembleRelease` in `android/` produces
`app/build/outputs/apk/release/app-release-unsigned.apk`. Do not submit it until
the four items above are settled.
