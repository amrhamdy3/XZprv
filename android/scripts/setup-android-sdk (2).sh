#!/usr/bin/env bash
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT
#
# Put a JDK 17 and an Android SDK with the packages this project pins in front
# of the build, and write the environment the rest of the job uses.
#
# The first run of .github/workflows/android.yml failed here: it called
# `sdkmanager` as if it were on PATH, and on GitHub's runner images it is not.
# This finds it under the SDK instead of assuming, and says where it looked when
# it cannot.
#
# Usage: setup-android-sdk.sh [package ...]
set -euo pipefail

packages=("$@")

say() { printf '%s\n' "$*"; }
die() { printf '%s\n' "$*" >&2; exit 1; }

# The JDK: 17, because that is what the Android Gradle Plugin in
# android/build.gradle needs. A runner image ships several under JAVA_HOME_17_X64
# and /usr/lib/jvm.
have_jdk17() { [ -n "${1:-}" ] && [ -x "$1/bin/java" ] && "$1/bin/java" -version 2>&1 | grep -q 'version "17'; }
if ! have_jdk17 "${JAVA_HOME:-}"; then
  for candidate in "${JAVA_HOME_17_X64:-}" /usr/lib/jvm/*17* /usr/lib/jvm/*-17-*; do
    if have_jdk17 "$candidate"; then JAVA_HOME="$candidate"; break; fi
  done
fi
have_jdk17 "${JAVA_HOME:-}" || die "no JDK 17 on this machine (JAVA_HOME=${JAVA_HOME:-unset})"
say "java: $("$JAVA_HOME/bin/java" -version 2>&1 | head -n 1) at $JAVA_HOME"
# sdkmanager is itself a Java program, and it needs this JDK: with an older
# `java` first on PATH it dies with UnsupportedClassVersionError before it
# installs anything.
PATH="$JAVA_HOME/bin:$PATH"
export PATH

# The SDK: ANDROID_HOME on GitHub's images, ANDROID_SDK_ROOT on older setups.
sdk_root="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}}"
[ -d "$sdk_root" ] || die "no Android SDK at $sdk_root"
say "sdk: $sdk_root"

sdkmanager="$(command -v sdkmanager || true)"
if [ -z "$sdkmanager" ]; then
  for candidate in "$sdk_root"/cmdline-tools/*/bin/sdkmanager "$sdk_root"/cmdline-tools/bin/sdkmanager "$sdk_root"/tools/bin/sdkmanager; do
    if [ -x "$candidate" ]; then sdkmanager="$candidate"; break; fi
  done
fi
[ -n "$sdkmanager" ] || die "no sdkmanager under $sdk_root (looked in cmdline-tools/*/bin, cmdline-tools/bin and tools/bin)"
say "sdkmanager: $sdkmanager"

if [ "${#packages[@]}" -gt 0 ]; then
  yes | "$sdkmanager" --sdk_root="$sdk_root" --licenses > /dev/null 2>&1 || true
  "$sdkmanager" --sdk_root="$sdk_root" --install "${packages[@]}"
fi

# What the build itself needs, whether or not it was just installed.
[ -d "$sdk_root/build-tools/34.0.0" ] || die "no build-tools 34.0.0 under $sdk_root"
[ -d "$sdk_root/platforms/android-34" ] || die "no platforms/android-34 under $sdk_root"

for pair in "JAVA_HOME=$JAVA_HOME" "ANDROID_HOME=$sdk_root" "ANDROID_SDK_ROOT=$sdk_root"; do
  if [ -n "${GITHUB_ENV:-}" ]; then printf '%s\n' "$pair" >> "$GITHUB_ENV"; fi
  export "$pair"
done
for path in "$JAVA_HOME/bin" "$sdk_root/build-tools/34.0.0" "$sdk_root/platform-tools" "$(dirname "$sdkmanager")" "$sdk_root/emulator"; do
  if [ -n "${GITHUB_PATH:-}" ]; then printf '%s\n' "$path" >> "$GITHUB_PATH"; fi
  PATH="$path:$PATH"
done
export PATH

for tool in java aapt2 apksigner adb; do
  say "$tool: $(command -v "$tool" || echo missing)"
done
