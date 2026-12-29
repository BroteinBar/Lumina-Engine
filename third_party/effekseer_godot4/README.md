# Effekseer for Godot 4 — Lumina's build

`project/addons/effekseer` is Effekseer for Godot 4 (https://github.com/effekseer/EffekseerForGodot4,
MIT, `LICENSE` here and in the addon) at tag **1.80.7**, built against Godot 4.5's API. Upstream's own
1.80 binaries need Godot 4.6; the source does not, so this build is how 1.80 effects play in a 4.5 engine. It is optional: Lumina's `effekseer` visual layer
uses it when present and falls back to built-in layers when not.

`lumina-manual-update.patch` adds what a deterministic host needs, and recolouring:

- `EffekseerEmitter3D.manual_update`: the emitter's effects stop following the engine's frame
  clock; `advance(frames)` moves them by exactly that many 1/60 s frames and `seek(frame)` moves
  them to a frame (backwards by replaying from a fresh start), so stepping and seeking land on the
  same image. `get_frame()` reports where it is.
- `EffekseerEmitter3D.random_seed`: the seed each `play()` starts from (-1: Effekseer's own), so
  random particles repeat.
- `EffekseerSystem.set_manual_time(bool)` / `set_time(seconds)`: the shader clock (scrolling and
  distorting materials) set by the host instead of accumulated from frame time.
- `EffekseerEmitter3D.recolor`: the effect in other colours while it plays (`LuminaRecolor` fills it in). Off by default, and then
  the picture is identical to before (compared pixel by pixel on 2026-12-24). It covers sprites, ribbons, rings, tracks and models with
  Effekseer's built-in shaders; effects with custom materials, GPU particles and 2D emitters keep their own colours.
- On OpenGL (the Compatibility renderer) effects no longer read the picture behind them, neither its depth nor its colour. Soft particles keep
  only their fade close to the camera, and distortions (heat shimmer) are not drawn. Reading either made the floor and the bodies vanish on a
  phone with edge smoothing on, and the copied colours came out blue and white. Vulkan is unchanged.
- Effekseer core: `Manager::SetRandomSeed` also records the seed, so a restart reuses it.

Checked on an NVIDIA render machine (Redot 26.2, Forward+) on 2026-12-23: 1.80.7 effects load, step and draw. The step / seek /
replay pixel comparison was made with the 1.70e.10 build and has not been repeated for this one.

Binaries: `bin/linux/libeffekseer.x86_64.so` and `bin/android/libeffekseer.arm64.so` are this build (the Android one
runs on a Galaxy S20, OpenGL, 2026-12-27). `bin/windows/libeffekseer.x86_64.dll` is still upstream 1.70e.10: it cannot open effects
made with 1.80 until it is rebuilt with `scripts/build_effekseer_windows.ps1` or `scripts/build_effekseer.sh --platform windows`.
