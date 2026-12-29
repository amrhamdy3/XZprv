#!/usr/bin/env bash
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT
#
# Install the APK on a running device, open it, and drive the first thing it
# does: create a key on the device. The android workflow runs this on an
# emulator; the same script works against a phone on adb.
#
# It fails when the app is not the resumed activity, when logcat shows a crash,
# or when the screen does not say a key was created. Evidence (screenshots, the
# activity dump, the UI dump, logcat) is written to $EMULATOR_OUT, which the
# workflow keeps as a run artifact.
set -euo pipefail

package=io.github.amrhamdy3.xzprv.vault
activity=$package/.MainActivity
out=${EMULATOR_OUT:-emulator}
apk=${1:-}

mkdir -p "$out/screenshots"
: > "$out/adb.txt"

say() { printf '%s\n' "$*" | tee -a "$out/adb.txt"; }
adb_run() { say "+ adb $*"; adb "$@" 2>&1 | tee -a "$out/adb.txt"; }

if [ -z "$apk" ]; then
  apk=$(find . -name 'xzprv-vault-*.apk' | head -n 1)
fi
test -n "$apk" || { echo "no APK found to install" >&2; exit 1; }
say "installing $apk"
adb_run install -r "$apk"

adb_run logcat -c
adb_run shell am start -W -n "$activity"
sleep 5

adb_run shell screencap -p /sdcard/1-first-run.png
adb pull /sdcard/1-first-run.png "$out/screenshots/1-first-run.png" > /dev/null 2>&1 || true

adb shell dumpsys activity activities > "$out/activities.txt" 2>&1 || true
if ! grep -qi "ResumedActivity.*$package" "$out/activities.txt"; then
  say "the app is not the resumed activity after launching"
  grep -i "$package" "$out/activities.txt" | head -n 20 >&2 || true
  exit 1
fi

adb logcat -d -s AndroidRuntime:E > "$out/logcat.txt" 2>&1 || true
if grep -q "FATAL EXCEPTION" "$out/logcat.txt"; then
  say "the app crashed"
  cat "$out/logcat.txt" >&2
  exit 1
fi

# Tap the first button the app offers, found by the text it shows rather than by
# a coordinate that would break the moment the layout moves.
adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || true
adb pull /sdcard/ui.xml "$out/ui-before.xml" > /dev/null 2>&1 || true
test -s "$out/ui-before.xml" || { echo "no UI dump; uiautomator did not answer" >&2; exit 1; }

python3 - "$out/ui-before.xml" "Create a key on this device" > "$out/tap.txt" <<'PY'
import re
import sys
import xml.etree.ElementTree as ET

tree = ET.parse(sys.argv[1])
want = sys.argv[2]
for node in tree.iter("node"):
    if node.get("text") == want:
        x1, y1, x2, y2 = (int(v) for v in re.findall(r"-?\d+", node.get("bounds", "")))
        print((x1 + x2) // 2, (y1 + y2) // 2)
        break
PY

x=""
y=""
read -r x y < "$out/tap.txt" || true
if [ -z "$x" ]; then
  say "the first screen does not offer the button"
  exit 1
fi
say "tapping $x,$y"
adb_run shell input tap "$x" "$y"
sleep 8

adb_run shell screencap -p /sdcard/2-key-created.png
adb pull /sdcard/2-key-created.png "$out/screenshots/2-key-created.png" > /dev/null 2>&1 || true
adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 || true
adb pull /sdcard/ui.xml "$out/ui-after.xml" > /dev/null 2>&1 || true

if ! grep -q "A new key is on this device" "$out/ui-after.xml"; then
  say "no key was created on the device"
  exit 1
fi

say "the app launched, made a key on the device, and drew both screens"
