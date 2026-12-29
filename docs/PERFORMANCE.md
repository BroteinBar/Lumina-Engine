# How fast it is

Measured in December 2026. Numbers of one machine are no promise for another; the scripts to measure yours are named.

## Desktop

Eight dressed fighters at 1080p on a Tesla V100: about 168 pictures a second (`project/tests/profile_4v4.gd`).

## A phone: Samsung Galaxy S20, eight fighters, 2000 x 900, held at 30 pictures a second

| Profile (`set_quality_profile`) | GPU time at the busiest moment, median, two runs | 95 of 100 pictures were ready within, two runs |
|---|---|---|
| Performance | 25.8 / 27.1 ms | 42.7 / 34.8 ms |
| **Balanced**: start here | 27.7 / 27.8 ms | 34.6 / 34.7 ms |
| Quality | 29.9 / 30.0 ms | 34.6 / 34.6 ms |

One picture may take 33.3 ms at this rate. Forty-eight fights in a row on Balanced (about three minutes) leaked nothing and did not heat the phone. Longer sessions were not measured.

- **Replacing four opponents takes about 50 ms** when it happens in one go. Use `prewarm_actor` during a transition.
- **The big impact and the camera cues of a last hit cost the most**; without both, the busiest moment was as quiet as standing still.
- **Outlines, hair springs and the size of pictures** can be set lower one by one: `set_outline_detail`, `set_spring_detail`, `set_render_scale`, `set_effect_density`. `pack-hero --target levels` makes three sizes of a hero.
- Android with OpenGL and MSAA needs [two repairs to Redot 26.2](../third_party/redot_patches/README.md). Vulkan does not.

Measure your own: `scripts/face_mobile.py --quality-trials` with eight compiled bundles, over adb.
