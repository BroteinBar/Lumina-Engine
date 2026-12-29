# Navigation acceptance host

Use this host to check repeated battle and menu changes with a single stage. It consumes compiled content supplied by the caller. It does not require the sample project inside the SDK.

From the repository root with Redot and the two compiled humanoids, sword and motion samples installed, run

```sh
PYTHONPATH=compiler:. .venv/bin/python -m pytest -q tests/test_sdk_host_integration.py::test_navigation_host
```

The test creates a temporary host, supplies the status ring and writes navigation.json with two absolute humanoid paths in `paths`, the combo path in `combo` and `motions_root` and `weapon_bundle_dir` in `opts`. The sample choreography deliberately checks exact hit and audio ticks. Change the expected trace if you change the clip. The host checks two waves per cycle and an interruption during the greeting. It requires stable node counts after returning from the offer.

For a device test run

```sh
.venv/bin/python scripts/navigation_mobile.py .work/navigation-review --cycles 24
```

Use a new staging directory. Follow the [Android build procedure](../../docs/FACE_WORKFLOW.md#android-check) with this directory and package `org.lumina.navigationcheck`. Capture only the app log. Look for one `LUMINA_NAV` record per cycle and a true completion in cleanup. Remove the temporary debug app when finished.

Each rendered cycle advances 524 simulation ticks over 262 frames. The first cycle has one fewer measured interval. Intervals span synchronous wave loading, and the separate loads array measures each replacement call. The initial stage setup precedes timing. This is a fixed-step stress workload with a 30 FPS cap. The scene uses standing and seated anchors, a plain box prop and a generic backdrop. It measures stage navigation, without a complete game UI or sound mixer.
