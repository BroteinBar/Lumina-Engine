# SPDX-License-Identifier: MPL-2.0
"""Stage 2a: textured mesh from the A-pose reference, via an image-to-3D model.

The model runs wherever it is installed. With `mesh.host` set, the worker script, the A-pose image
and a job file are copied there over ssh/scp, run with that host's interpreter, and the results are
copied back; without it the worker runs locally. See workers/hy3d_worker.py for what it produces.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from typing import Any, Dict

WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "workers", "hy3d_worker.py")
OUTPUTS = ["shape_raw.glb", "shape.glb", "textured.obj", "textured.mtl", "textured.jpg", "worker_report.json"]
JOB_KEYS = ["model_root", "weights", "python_path", "free_url", "seed", "steps", "octree_resolution", "guidance",
            "target_faces", "texture_size", "views"]


class MeshGenError(RuntimeError):
    pass


def _run(cmd, timeout, log):
    log("[forge] $ " + " ".join(shlex.quote(c) for c in cmd)[:300])
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, text=True)
    tail = "\n".join(p.stdout.strip().splitlines()[-25:])
    if p.returncode != 0:
        raise MeshGenError("command failed (%d):\n%s" % (p.returncode, tail))
    return p.stdout


def generate(apose_png: str, out_dir: str, cfg: Dict[str, Any], log=print) -> Dict[str, Any]:
    m = cfg["mesh"]
    for k in ("python", "model_root", "weights"):
        if not m.get(k):
            raise MeshGenError("mesh.%s is not set in the forge config" % k)
    os.makedirs(out_dir, exist_ok=True)
    job = {k: m[k] for k in JOB_KEYS}
    host = m.get("host")
    if host:
        work = m.get("workdir") or "/tmp/lumina_forge"
        remote = "%s/%s" % (work.rstrip("/"), os.path.basename(os.path.abspath(out_dir)))
        job.update({"image": remote + "/apose.png", "out_dir": remote})
        local_job = os.path.join(out_dir, "mesh_job.json")
        with open(local_job, "w") as fh:
            json.dump(job, fh, indent=1, sort_keys=True)
        _run(["ssh", host, "mkdir -p %s" % shlex.quote(remote)], 60, log)
        _run(["scp", "-q", WORKER, local_job, "%s:%s/" % (host, remote)], 300, log)
        _run(["scp", "-q", apose_png, "%s:%s/apose.png" % (host, remote)], 300, log)
        _run(["ssh", host, "cd %s && %s hy3d_worker.py mesh_job.json" % (shlex.quote(remote), shlex.quote(m["python"]))],
             int(m["timeout_s"]), log)
        _run(["scp", "-q"] + ["%s:%s/%s" % (host, remote, f) for f in OUTPUTS] + [out_dir + "/"], 600, log)
    else:
        job.update({"image": os.path.abspath(apose_png), "out_dir": os.path.abspath(out_dir)})
        local_job = os.path.join(out_dir, "mesh_job.json")
        with open(local_job, "w") as fh:
            json.dump(job, fh, indent=1, sort_keys=True)
        shutil.copy(WORKER, os.path.join(out_dir, "hy3d_worker.py"))
        _run([m["python"], os.path.join(out_dir, "hy3d_worker.py"), local_job], int(m["timeout_s"]), log)
    missing = [f for f in OUTPUTS if not os.path.isfile(os.path.join(out_dir, f))]
    if missing:
        raise MeshGenError("worker did not produce: %s" % ", ".join(missing))
    with open(os.path.join(out_dir, "worker_report.json")) as fh:
        return json.load(fh)
