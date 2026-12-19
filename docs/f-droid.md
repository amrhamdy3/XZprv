# F-Droid readiness

Nothing has been submitted to F-Droid, and nothing here is submittable today.
This page is the gap list: what F-Droid requires, what this repository has, and
which requirement is the one that stops everything else.

Checked on 15 Dec 2026 against:

- <https://f-droid.org/en/docs/Inclusion_Policy/>
- <https://f-droid.org/en/docs/Submitting_to_F-Droid_Quick_Start_Guide/>
- <https://f-droid.org/en/docs/Build_Metadata_Reference/>

## The short answer

There is no Android app to list. XZprv is Python with a GTK 3 desktop console;
nothing in this repository produces an APK, and python-for-android, the toolchain
F-Droid uses for Python apps, builds SDL2/Kivy front ends rather than a GTK 3
one. So the first requirement, an application, is the one we do not meet, and
every other requirement below is downstream of it.

The second blocker is a rule rather than a tool: F-Droid's quality section says
"Demo applications shouldn't be included" and that an app "should be functional
and implement all the features described in the description". This build holds
no funds of its own; it sends and receives on stagenet, and mainnet only with an
explicit opt-in, so its own description would have to say exactly that, which is
still the description of a demo.

One thing a reader will meet next to this page: the `android-vault` branch of
this repository carries an experimental Android build, tagged `android-v0.1.1`,
with `applicationId io.github.amrhamdy3.xzprv.vault`, `versionCode 2` and
`versionName 0.1.1`. It is not on `main`, no release in this repository carries
it, and nothing has been submitted to F-Droid. The gap list below describes
`main`, which is what the desktop releases are built from.

## What F-Droid requires, and where we stand

| requirement | source | state |
| --- | --- | --- |
| an application to list, built from public source | Inclusion Policy, Build Transparency | **absent**: no Android app, no APK, no build |
| a FOSS licence in the repository | Inclusion Policy, Free Software Requirement | met: MIT, `LICENSE` |
| FOSS-only dependencies and build toolchain | Inclusion Policy | not testable until an Android build exists; the Python side has no dependencies at all (`pyproject.toml`, `dependencies = []`) |
| no proprietary analytics, tracking or ad SDKs | Inclusion Policy | met: nothing of the kind is present |
| the published binary really is built from that source | Inclusion Policy, Build Transparency | true of the desktop releases we build ourselves; no APK exists to check |
| `versionName` and `versionCode` in the manifest, one tag per released version | Quick Start, upstream metadata | tags exist; there is no manifest |
| upstream Fastlane metadata: `short_description.txt` under 80 characters with no trailing dot, `full_description.txt`, `images/icon.png`, two or more `phoneScreenshots`, and `changelogs/<versionCode>.txt` under 500 characters | Quick Start, upstream metadata | **absent** |
| a `metadata/<appid>.yml` in fdroiddata with a `Builds:` entry and a working build recipe | Build Metadata Reference | draft only: `fdroid/me.xzprv.wallet.yml` |
| an application id that does not duplicate another domain's | Inclusion Policy, Security and Legal | proposed as `me.xzprv.wallet`, the reverse of the project site; the build on `android-vault` uses `io.github.amrhamdy3.xzprv.vault`, so the two must be reconciled and the id must match the manifest before any submission |
| functional, useful to end users, implements what it describes; demos excluded | Inclusion Policy, Quality Control | **partly met**: it sends and receives on stagenet, but it is a test prototype, mainnet sending is untested, and nothing is audited |
| actively maintained | Inclusion Policy, Quality Control | met so far: one maintainer, weekly work |
| no downloading of executables without opt-in consent | Inclusion Policy | met: the engines ship in the release archives, nothing downloads |
| donation links verified by upstream | Inclusion Policy | not applicable: the app lists no donation link of its own |

## The draft metadata

`fdroid/me.xzprv.wallet.yml` is the metadata file in the shape fdroiddata
expects. It is a draft: the `Builds:` block has no recipe because there is no
Android build to build, the version fields are placeholders, and it would fail
`fdroid lint`. Do not submit it.

## What would have to be true before a submission

1. An Android application, written against the engine boundary, that can receive
   and send on a chain, which is the wallet work itself, not packaging.
2. A `versionName`/`versionCode` in its manifest, and a tagged commit for every
   version F-Droid would build.
3. Fastlane metadata in the repository: the short and full descriptions, an
   icon, at least two phone screenshots, and a changelog per version code.
4. A `Builds:` recipe that builds that APK from the tagged source with a FOSS
   toolchain, verified by running it.
5. A description that is true of the build: today the honest description is a
   test prototype, and F-Droid's quality rules exclude that.
