#!/usr/bin/env bash
# SPDX-License-Identifier: MPL-2.0
# Build Lumina's Effekseer for Godot 4 fork (1.80.7 + lumina-manual-update.patch, against Godot 4.5's API) and install
# the resulting binaries into project/addons/effekseer/bin/<platform>/.
#
# Usage:
#   scripts/build_effekseer.sh [--platform linux|android|windows|all] [--work-dir DIR]
#                              [--ndk-root DIR] [--android-api LEVEL]
#
# Defaults:
#   --platform linux         (pass android, windows, or all for cross-builds)
#   --work-dir .work/efk_build
#   --ndk-root auto-detected from ANDROID_NDK_ROOT, ANDROID_HOME or ANDROID_SDK_ROOT
#   --android-api 24
#
# Requirements:
#   - All targets: git, python3 (creates a local scons venv inside work-dir)
#   - linux:       gcc/g++ (C++17)
#   - android:     Android NDK (tried with 26.1)
#   - windows:     x86_64-w64-mingw32-g++ (for Linux cross-compile), or run
#                  scripts/build_effekseer_windows.ps1 natively on Windows with MSVC.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLATFORM="linux"
WORK="${ROOT}/.work/efk_build"
NDK_ROOT="${ANDROID_NDK_ROOT:-}"
ANDROID_API="24"
TAG="1.80.7"
GODOT_CPP="godot-4.5-stable"      # upstream builds 1.80 against 4.6, which the engine here cannot load

while [[ $# -gt 0 ]]; do
  case "$1" in
    --platform)
      PLATFORM="$2"; shift 2 ;;
    --work-dir)
      WORK="$2"; shift 2 ;;
    --ndk-root)
      NDK_ROOT="$2"; shift 2 ;;
    --android-api)
      ANDROID_API="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,20p' "$0"; exit 0 ;;
    *)
      # Backwards-compatible positional work_dir argument.
      WORK="$1"; shift ;;
  esac
done

case "${PLATFORM}" in
  linux|android|windows|all) ;;
  *)
    echo "ERROR: unsupported --platform '${PLATFORM}' (expected linux|android|windows|all)" >&2
    exit 2 ;;
esac

detect_ndk() {
  if [[ -n "${NDK_ROOT}" && -d "${NDK_ROOT}/toolchains/llvm/prebuilt" ]]; then
    echo "${NDK_ROOT}"
    return 0
  fi
  for base in "${ANDROID_HOME:-}/ndk" "${ANDROID_SDK_ROOT:-}/ndk"; do
    [[ -d "${base}" ]] || continue
    # Prefer NDK 26.x if present (broadly compatible with godot-cpp 4.2/4.3); else newest installed.
    for cand in "${base}"/26.* "${base}"/*; do
      if [[ -d "${cand}/toolchains/llvm/prebuilt" ]]; then
        echo "${cand}"
        return 0
      fi
    done
  done
  return 1
}

mkdir -p "${WORK}"
cd "${WORK}"

if [[ ! -d EffekseerForGodot4 ]]; then
  git clone -q --depth 1 --branch "${TAG}" --recurse-submodules --shallow-submodules \
    https://github.com/effekseer/EffekseerForGodot4.git
  git -C EffekseerForGodot4 apply "${ROOT}/third_party/effekseer_godot4/lumina-manual-update.patch"
  rm -rf EffekseerForGodot4/Dev/Cpp/godot-cpp
  git clone -q --depth 1 --branch "${GODOT_CPP}" https://github.com/godotengine/godot-cpp.git EffekseerForGodot4/Dev/Cpp/godot-cpp
fi

if [[ ! -x sconsenv/bin/scons ]]; then
  python3 -m venv sconsenv
  sconsenv/bin/pip -q install scons
fi

SCONS="${WORK}/sconsenv/bin/scons"
PY="${WORK}/sconsenv/bin/python"
JOBS="$(( $(nproc) / 2 ))"
[[ "${JOBS}" -lt 1 ]] && JOBS=1

cd "${WORK}/EffekseerForGodot4/Dev/Cpp"
"${PY}" -c "
import os, sys
sys.path.insert(0, os.getcwd())
bg = __import__('godot-cpp.binding_generator').binding_generator
os.chdir('godot-cpp'); bg.generate_bindings('gdextension/extension_api.json', False, bits='64')"

build_linux() {
  echo "=== Building Effekseer (linux x86_64) ==="
  "${SCONS}" -j"${JOBS}" platform=linux arch=x86_64 target=template_release use_static_cpp=no
  install -m 755 ../Godot/addons/effekseer/bin/linux/libeffekseer.x86_64.so \
    "${ROOT}/project/addons/effekseer/bin/linux/libeffekseer.x86_64.so"
  echo "installed ${ROOT}/project/addons/effekseer/bin/linux/libeffekseer.x86_64.so"
}

build_android() {
  local ndk
  if ! ndk="$(detect_ndk)"; then
    echo "ERROR: Android NDK not found. Pass --ndk-root or set ANDROID_NDK_ROOT." >&2
    exit 1
  fi
  echo "=== Building Effekseer (android arm64, API ${ANDROID_API}, NDK ${ndk}) ==="
  ANDROID_HOME="" ANDROID_SDK_ROOT="" ANDROID_NDK_ROOT="${ndk}" \
    "${SCONS}" -j"${JOBS}" platform=android arch=arm64 android_api_level="${ANDROID_API}" target=template_release
  install -m 755 ../Godot/addons/effekseer/bin/android/libeffekseer.arm64.so \
    "${ROOT}/project/addons/effekseer/bin/android/libeffekseer.arm64.so"
  echo "installed ${ROOT}/project/addons/effekseer/bin/android/libeffekseer.arm64.so"
}

build_windows() {
  if ! command -v x86_64-w64-mingw32-g++ >/dev/null 2>&1; then
    echo "ERROR: x86_64-w64-mingw32-g++ not found on PATH." >&2
    echo "Install mingw64-gcc-c++ on Linux or run scripts/build_effekseer_windows.ps1 on Windows." >&2
    exit 1
  fi
  echo "=== Building Effekseer (windows x86_64 via MinGW) ==="
  "${SCONS}" -j"${JOBS}" platform=windows arch=x86_64 use_mingw=yes target=template_release
  install -m 755 ../Godot/addons/effekseer/bin/windows/libeffekseer.x86_64.dll \
    "${ROOT}/project/addons/effekseer/bin/windows/libeffekseer.x86_64.dll"
  echo "installed ${ROOT}/project/addons/effekseer/bin/windows/libeffekseer.x86_64.dll"
}

case "${PLATFORM}" in
  linux)   build_linux ;;
  android) build_android ;;
  windows) build_windows ;;
  all)
    build_linux
    build_android
    build_windows ;;
esac
