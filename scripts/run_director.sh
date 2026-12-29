#!/usr/bin/env bash
# SPDX-License-Identifier: MPL-2.0
# Lumina Director launcher.
#
#   scripts/run_director.sh                       -> open the interactive Director Viewer (GUI)
#   scripts/run_director.sh --headless --choreography combo_3hit_1h --frames 0,18,36 --out /tmp/x
#                                                 -> deterministic capture (headless / dummy renderer)
#   scripts/run_director.sh --choreography ultimate_s3_2h --frames 0,50,76 --out /tmp/y
#                                                 -> deterministic capture WITH rendering (needs a display/GPU)
#
# Capture args (forwarded to project/director/headless_capture.gd):
#   --choreography <name_or_path> --frames a,b,c --out <dir> [--skin <id>] [--weapon <id>] [--preset <name>]
#   [--target-skin <id>] [--size WxH] [--roster 4v4|boss_4v1] [--formation <preset>]
#   [--character-camera <slot>] [--character-camera-<param> <value>] [--no-strict]
# Launcher-only flags: --headless, --rendering-driver <drv>, --xvfb, --reimport, --no-strict-log
# The engine is found by scripts/engine.py: $REDOT, else redot, godot4 or godot on the PATH.
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROJECT_DIR="${REPO_ROOT}/project"
ENGINE="$(python3 "${SCRIPT_DIR}/engine.py")"
if [[ -z "${ENGINE}" ]]; then
  echo "run_director.sh: no Redot/Godot binary found. Set REDOT to its path." >&2
  exit 127
fi

ENGINE_FLAGS=()
FWD_ARGS=()
HEADLESS=0
CAPTURE=0
XVFB=0
REIMPORT=0
STRICT_LOG=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --headless) HEADLESS=1; ENGINE_FLAGS+=("--headless"); shift ;;
    --rendering-driver) ENGINE_FLAGS+=("--rendering-driver" "$2"); shift 2 ;;
    --xvfb) XVFB=1; shift ;;
    --reimport) REIMPORT=1; shift ;;
    --no-strict-log) STRICT_LOG=0; shift ;;
    --choreography|--frames|--out) CAPTURE=1; FWD_ARGS+=("$1" "$2"); shift 2 ;;
    *) FWD_ARGS+=("$1"); shift ;;
  esac
done

# Make sure the project's global class cache exists and is current (class_name resolution for
# --script runs, and the imported SPIR-V of the contour .glsl): re-import when it is missing, when
# asked, or when any script/shader is newer than it.
CACHE="${PROJECT_DIR}/.godot/global_script_class_cache.cfg"
if [[ -f "${CACHE}" ]] && [[ -n "$(find "${PROJECT_DIR}/addons" "${PROJECT_DIR}/director" \( -name '*.gd' -o -name '*.gdshader' -o -name '*.gdshaderinc' -o -name '*.glsl' -o -name '*.tscn' \) -newer "${CACHE}" -print -quit 2>/dev/null)" ]]; then
  REIMPORT=1
fi
if [[ ! -f "${CACHE}" || "${REIMPORT}" == "1" ]]; then
  "${ENGINE}" --headless --path "${PROJECT_DIR}" --import >/dev/null 2>&1 || true
  [[ -f "${CACHE}" ]] && touch "${CACHE}"
fi

if [[ "${CAPTURE}" == "0" ]]; then
  # Interactive viewer
  exec "${ENGINE}" "${ENGINE_FLAGS[@]}" --path "${PROJECT_DIR}" -- "${FWD_ARGS[@]}"
fi

# Capture mode
RUNNER=("${ENGINE}" "${ENGINE_FLAGS[@]}" --path "${PROJECT_DIR}" --script res://director/headless_capture.gd -- "${FWD_ARGS[@]}")
if [[ "${HEADLESS}" == "0" && -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
  if [[ "${XVFB}" == "1" ]] && command -v xvfb-run >/dev/null 2>&1; then
    RUNNER=(xvfb-run -a -s "-screen 0 1280x720x24" "${RUNNER[@]}")
  else
    echo "run_director.sh: no display found; falling back to --headless (render capture skipped)." >&2
    RUNNER=("${ENGINE}" --headless --path "${PROJECT_DIR}" --script res://director/headless_capture.gd -- "${FWD_ARGS[@]}")
  fi
fi

LOG="$(mktemp -t lumina_director.XXXXXX.log)"
"${RUNNER[@]}" 2>&1 | tee "${LOG}"
RC=${PIPESTATUS[0]}

if [[ "${STRICT_LOG}" == "1" ]]; then
  if grep -E "SCRIPT ERROR|Parse Error|SHADER ERROR|Failed to load script|Compile Error|Invalid call|Identifier not found|^ERROR:" "${LOG}" >/dev/null 2>&1; then
    echo "run_director.sh: engine log contains script/shader errors (see above)." >&2
    [[ "${RC}" == "0" ]] && RC=2
  fi
fi
rm -f "${LOG}"
exit "${RC}"
