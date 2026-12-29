# SPDX-License-Identifier: MPL-2.0
"""Minimal ComfyUI HTTP client: upload an image, queue a workflow, wait, download its outputs."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


class ComfyError(RuntimeError):
    pass


class Comfy:
    def __init__(self, url: str, timeout_s: float = 600.0):
        if not url:
            raise ComfyError("no ComfyUI url configured (comfy.url in the forge config)")
        self.url = url.rstrip("/")
        self.timeout_s = timeout_s
        self.reads_once: Optional[bool] = None                # asked at the first drawing

    def _ask(self, what: Any) -> bytes:
        try:
            with urllib.request.urlopen(what, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:                   # its answer names what is missing: a model file, a node
            raise ComfyError("ComfyUI at %s refused: %s %s" % (self.url, e, e.read().decode("utf-8", "replace")[:1500])) from e
        except urllib.error.URLError as e:
            raise ComfyError("no answer from ComfyUI at %s: %s. Is it running?" % (self.url, e.reason)) from e

    def _get(self, path: str) -> bytes:
        return self._ask(self.url + path)

    def _post_json(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        req = urllib.request.Request(self.url + path, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        body = self._ask(req)
        return json.loads(body) if body else {}

    def upload_image(self, png: bytes, name: str) -> str:
        boundary = uuid.uuid4().hex
        parts = [
            b"--" + boundary.encode(),
            b'Content-Disposition: form-data; name="image"; filename="%s"' % name.encode(),
            b"Content-Type: image/png", b"", png,
            b"--" + boundary.encode(),
            b'Content-Disposition: form-data; name="overwrite"', b"", b"true",
            b"--" + boundary.encode() + b"--", b"",
        ]
        req = urllib.request.Request(self.url + "/upload/image", b"\r\n".join(parts),
                                     {"Content-Type": "multipart/form-data; boundary=" + boundary})
        return json.loads(self._ask(req))["name"]

    def quicker(self, workflow: Dict[str, Any]) -> Dict[str, Any]:
        """The workflow with Lumina's own reader of reference pictures, where this ComfyUI has it (comfyui/lumina_fast_reader) and the unwanted words are never looked at."""
        slow = [k for k, n in workflow.items() if n["class_type"] == "TextEncodeQwenImage21"]
        if not slow or any(n["inputs"].get("cfg", 1.0) != 1.0 for n in workflow.values() if n["class_type"].startswith("KSampler")):
            return workflow
        if self.reads_once is None:
            try:
                self.reads_once = "LuminaReadReference" in json.loads(self._get("/object_info/LuminaReadReference"))
            except Exception:                                 # an old ComfyUI: draw as before
                self.reads_once = False
        return {k: {**n, "class_type": "LuminaReadReference"} if k in slow else n for k, n in workflow.items()} if self.reads_once else workflow

    def run(self, workflow: Dict[str, Any]) -> List[bytes]:
        """Queue a workflow and return the PNG bytes of every SaveImage output, in node order."""
        workflow = self.quicker(workflow)
        pid = self._post_json("/prompt", {"prompt": workflow})["prompt_id"]
        t0 = time.time()
        while True:
            hist = json.loads(self._get("/history/" + pid))
            if pid in hist:
                entry = hist[pid]
                for m in entry.get("status", {}).get("messages", []):
                    if m[0] == "execution_error":
                        raise ComfyError("ComfyUI execution error: %s" % json.dumps(m[1])[:800])
                images = []
                for node_id in sorted(entry.get("outputs", {}), key=lambda s: (len(s), s)):
                    for img in entry["outputs"][node_id].get("images", []):
                        q = urllib.parse.urlencode({"filename": img["filename"], "subfolder": img.get("subfolder", ""),
                                                    "type": img.get("type", "output")})
                        images.append(self._get("/view?" + q))
                if not images:
                    raise ComfyError("ComfyUI job %s ended without a picture; was it cancelled?" % pid)
                return images
            if time.time() - t0 > self.timeout_s:
                raise ComfyError("ComfyUI job %s timed out" % pid)
            time.sleep(1.0)

    def free(self) -> None:
        """Ask ComfyUI to unload its models (so a later GPU stage has the memory)."""
        try:
            self._post_json("/free", {"unload_models": True, "free_memory": True})
        except Exception:
            pass


DIRTY = 4.5                                                   # clean pages measure 1 to 3, dirty ones 5 to 140


def dirt(png: bytes) -> float:
    """How unquiet the page round a drawing is. Blocks along its edge are measured; the quietest quarter speaks for the page, since the figure may touch the rest."""
    import io

    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).astype(float)
    n, w = max(a.shape[0] // 16, 1), max(a.shape[1] // 16, 1)
    found = []
    for i in range(16):
        for y, x in ((0, i * w), (a.shape[0] - n, i * w), (i * n, 0), (i * n, a.shape[1] - w)):
            b = a[y:y + n, x:x + w].reshape(-1, 3)
            found.append(np.percentile(np.abs(b - np.median(b, 0)).max(1), 95))
    return float(np.percentile(found, 25))


def draw_clean(service: Any, build: Callable[[int], Dict[str, Any]], seed: int, name: str, aside: Optional[Path] = None, log: Callable[[str], None] = print) -> bytes:
    """One drawing with a clean page. An image model that edits a picture sometimes gives it a grain, more with every picture made from a picture, and the grain ends
    up in measurements and on clothes. A dirty one is drawn again with seeds 10, 20 and 30 further on; the cleanest is taken and the others go to `aside`."""
    tries = []
    for s in range(seed, seed + 40, 10):
        png = service.run(build(s))[0]
        tries.append((dirt(png), s, png))
        if tries[-1][0] < DIRTY:
            break
    tries.sort(key=lambda t: t[:2])
    if aside is not None and tries[1:]:
        aside.mkdir(parents=True, exist_ok=True)
        for _, s, png in tries[1:]:
            (aside / ("%s_seed%d.png" % (name, s))).write_bytes(png)
    if tries[1:]:
        log("[lumina] %s: %d dirty drawing(s) set aside, seed %d taken" % (name, len(tries) - 1, tries[0][1]))
    if tries[0][0] >= DIRTY:
        log("[lumina] warning: %s has a dirty page with every seed tried (%.0f, clean is under %.0f): look at it before you use it" % (name, tries[0][0], DIRTY))
    return tries[0][2]
