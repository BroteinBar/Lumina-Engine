# Two repairs for Redot 26.2, needed on Android only

Lumina runs on the ordinary Redot editor and on ordinary desktop exports. These patches matter for one case: an **Android** app drawn with the **OpenGL (Compatibility)** renderer and **MSAA** switched on.

| Patch | What goes wrong without it |
|---|---|
| `0001-msaa-fbo-leak.patch` | With MSAA plus glow, a 3D scale other than 1 or colour adjustments, Redot makes a new frame buffer several times a frame and never frees the old one: about 250 KB a frame, 14 MB a second, until Android closes the app |
| `0002-msaa-depth-kept-when-screen-read.patch` | When an effect reads the picture (heat shimmer does), the depth samples are thrown away, and everything drawn afterwards ignores what stands in front of it |

**Without the patches**: leave MSAA off on phones. Nothing else has to change.

**With them**: put both into the Redot 26.2 source and build the Android export templates.

```sh
git apply 0001-msaa-fbo-leak.patch 0002-msaa-depth-kept-when-screen-read.patch
scons platform=android target=template_release arch=arm64 production=yes
```

Measured on a Galaxy S20: a fight of eight ran for four minutes at 373 to 376 MB, at the same speed as before. No other phone was tried.

**Newer engines.** Godot repaired the first fault for its 4.8 ([pull request 118804](https://github.com/godotengine/godot/pull/118804)). In our tests that repair left the picture frozen after glow was switched off while the game ran; the patch here does not.
Redot 26.3, its 26.4 branch and its master did not have the repair yet on 2026-12-27. Look again before building: once your engine has it, the first patch is no longer needed.

The patches change Redot's own files and are offered under Redot's licence (MIT).
