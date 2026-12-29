#!/usr/bin/env bash
# SPDX-License-Identifier: MPL-2.0
# Deterministic build of every sample bundle into project/samples/compiled/:
# the Seed-san character (+ default / moonlight_crimson skins), both weapons, and validation of
# every sample choreography. Run scripts/fetch_sample_assets.py first.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${ROOT}/.venv/bin/python"
SAMPLES="${ROOT}/project/samples"
COMPILED="${SAMPLES}/compiled"

if [[ ! -f "${SAMPLES}/raw/characters/Seed-san.vrm" ]]; then
  echo "compile_samples.sh: raw assets missing; run .venv/bin/python scripts/fetch_sample_assets.py" >&2
  exit 1
fi
rm -rf "${COMPILED}"
mkdir -p "${COMPILED}"
"${PY}" -m lumina_compiler.cli character "${SAMPLES}/characters/seed_san/character.yaml" --out "${COMPILED}/characters/seed_san"
# the CC0 VRoid base bodies (with and without their own hair) the part library builds on
for c in vroid_male vroid_male_bald vroid_female vroid_female_bald; do
  if [[ -f "${SAMPLES}/characters/${c}/character.yaml" ]]; then
    "${PY}" -m lumina_compiler.cli character "${SAMPLES}/characters/${c}/character.yaml" --out "${COMPILED}/characters/${c}"
  fi
done
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/anime_sword_1h/weapon.yaml" --out "${COMPILED}/weapons/anime_sword_1h"
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/anime_greatsword_2h/weapon.yaml" --out "${COMPILED}/weapons/anime_greatsword_2h"
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/lumina_spear/weapon.yaml" --out "${COMPILED}/weapons/lumina_spear"
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/lumina_recurve_bow/weapon.yaml" --out "${COMPILED}/weapons/lumina_recurve_bow"
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/lumina_whip_blade/weapon.yaml" --out "${COMPILED}/weapons/lumina_whip_blade"
"${PY}" -m lumina_compiler.cli weapon "${SAMPLES}/weapons/kaykit_staff/weapon.yaml" --out "${COMPILED}/weapons/kaykit_staff"
# generated moves for the male base in both sample styles (into the bundle's moves/ folder, where a
# choreography's `moves` track finds them)
for st in heavy_deliberate light_quick; do
  "${PY}" -m lumina_compiler.cli generate-moves --character "${COMPILED}/characters/vroid_male" \
    --profile "${SAMPLES}/styles/${st}.style.yaml" --weapon "${COMPILED}/weapons/anime_greatsword_2h" \
    --priors "${SAMPLES}/moves/reference_priors.json" \
    --moves "${SAMPLES}/moves/blade_overhead_cleave.move.yaml" "${SAMPLES}/moves/blade_horizontal_slash.move.yaml" \
      "${SAMPLES}/moves/blade_thrust.move.yaml" "${SAMPLES}/moves/idle_stance.move.yaml"
  "${PY}" -m lumina_compiler.cli generate-moves --character "${COMPILED}/characters/vroid_male" \
    --profile "${SAMPLES}/styles/${st}.style.yaml" --priors "${SAMPLES}/moves/reference_priors.json" \
    --moves "${SAMPLES}/moves/fist_straight.move.yaml" "${SAMPLES}/moves/kick_roundhouse.move.yaml" \
      "${SAMPLES}/moves/kick_front.move.yaml" "${SAMPLES}/moves/idle_unarmed.move.yaml" \
      "${SAMPLES}/moves/react_hit_light.move.yaml" "${SAMPLES}/moves/react_hit_heavy.move.yaml"
  "${PY}" -m lumina_compiler.cli generate-moves --character "${COMPILED}/characters/vroid_male" \
    --profile "${SAMPLES}/styles/${st}.style.yaml" --weapon "${COMPILED}/weapons/lumina_whip_blade" \
    --priors "${SAMPLES}/moves/reference_priors.json" --moves "${SAMPLES}/moves/whip_lash.move.yaml"
done
for m in "${SAMPLES}"/motions/*/motion.yaml "${SAMPLES}"/motions_cc0/*/motion.yaml; do
  id="$(basename "$(dirname "${m}")")"
  "${PY}" -m lumina_compiler.cli motion "${m}" --out "${COMPILED}/motions/${id}.lumina_motion.json"
done
"${PY}" -m lumina_compiler.cli validate-choreography "${SAMPLES}"/choreography/*.yaml
# the commercial-safe archetype sampler must also pass against the CC0 motion library alone
"${PY}" -m lumina_compiler.cli validate-choreography "${SAMPLES}/choreography/archetype_sampler.yaml" --commercial-only --motions-dir "${SAMPLES}"
# Compiled bundles are loaded at runtime by GLTFDocument / Image.load_from_file, not imported as
# editor resources; .gdignore keeps the editor from re-importing them on every scan.
touch "${COMPILED}/.gdignore"
"${PY}" -m lumina_compiler.cli hash "${COMPILED}" > "${ROOT}/project/samples/compiled.sha256"
echo "compile_samples.sh: done ($(wc -l < "${ROOT}/project/samples/compiled.sha256") files, hashes in project/samples/compiled.sha256)"
