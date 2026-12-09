#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -eu

if [ "$#" -ne 5 ] || [ -z "$5" ]; then
  printf 'usage: bash check-before-transfer.sh WHEELHOUSE APPROVED_LOCK TARGET_JSON MARKERS_JSON NEW_OUTPUT_DIR\n' >&2
  exit 2
fi
wheelhouse=$1
lock=$2
target=$3
markers=$4
out=$5
relay=${WHEEL_RELAY:-wheel-relay}

if [ "$("$relay" --version)" != "0.2.0" ]; then
  printf 'This example requires the verified Wheel Relay 0.2.0 release.\n' >&2
  exit 2
fi

# A pre-existing path is never reused. Run only in an operator-owned scratch parent.
mkdir -- "$out"
mkdir -- "$out/pending"
"$relay" bundle --wheelhouse="$wheelhouse" --target="$target" --lock="$lock" \
  --output="$out/pending/bundle"
"$relay" verify --bundle="$out/pending/bundle" --trusted-lock="$lock" \
  --trusted-target="$target"
"$relay" check-deps --bundle="$out/pending/bundle" --trusted-lock="$lock" \
  --marker-env="$markers" >"$out/pending/metadata-audit.json"
mv -- "$out/pending" "$out/ready"
printf 'Preflight passed. Review %s/ready/metadata-audit.json before transferring its bundle.\n' "$out"
