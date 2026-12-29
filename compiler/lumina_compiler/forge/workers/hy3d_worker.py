# SPDX-License-Identifier: MPL-2.0
"""Image-to-3D worker for the Lumina forge (stage 2), run on the machine that hosts the model.

Self-contained on purpose: it is copied to the GPU host and run with that host's interpreter, so it
imports nothing from lumina_compiler. Every path and setting arrives in a JSON job file:

    python hy3d_worker.py job.json

job = {
  "image": "apose.png",            RGBA, transparent background, character centred
  "out_dir": ".",                  results land here
  "model_root": ..., "weights": ..., "python_path": [...],
  "free_url": null | "http://.../free",
  "seed": 42, "steps": 50, "octree_resolution": 384, "guidance": 5.0,
  "target_faces": 40000, "texture_size": 2048, "views": 6
}

Uses the Hunyuan3D-2.1 layout: hy3dshape (DiT flow-matching shape) + hy3dpaint (multiview PBR
texture). Writes shape_raw.glb, shape.glb (cleaned, reduced), textured.obj / .mtl / .jpg and
worker_report.json.
"""
import gc
import json
import os
import sys
import time
import types
import urllib.request


def main(job_path):
    job = json.load(open(job_path))
    for sp in job.get("python_path", []):
        if sp not in sys.path:
            sys.path.append(sp)          # after the host interpreter's own packages: its torch wins
    root, weights = job["model_root"], job["weights"]
    for sub in ("hy3dshape", "hy3dpaint", "hy3dpaint/custom_rasterizer", ""):
        sys.path.insert(0, os.path.join(root, sub))
    sys.modules.setdefault("bpy", types.ModuleType("bpy"))   # optional glb export in hy3dpaint
    out = os.path.abspath(job["out_dir"])
    os.makedirs(out, exist_ok=True)
    image_path = os.path.abspath(job["image"])
    report = {"job": job, "stages": {}}

    if job.get("free_url"):
        try:
            req = urllib.request.Request(job["free_url"], json.dumps({"unload_models": True, "free_memory": True}).encode(),
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=30).read()
            time.sleep(2)
            report["freed"] = job["free_url"]
        except Exception as exc:  # a missing service is not an error
            report["freed"] = "failed: %s" % exc

    import torch
    from PIL import Image
    os.chdir(root)
    report["device"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"

    # ---------------------------------------------------------------- shape
    t0 = time.time()
    from hy3dshape.pipelines import Hunyuan3DDiTFlowMatchingPipeline
    from hy3dshape.postprocessors import DegenerateFaceRemover, FaceReducer, FloaterRemover
    image = Image.open(image_path).convert("RGBA")
    pipe = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(weights, subfolder="hunyuan3d-dit-v2-1")
    mesh = pipe(image=image, num_inference_steps=int(job["steps"]), octree_resolution=int(job["octree_resolution"]),
                guidance_scale=float(job["guidance"]), generator=torch.Generator(device="cuda").manual_seed(int(job["seed"])))[0]
    mesh.export(os.path.join(out, "shape_raw.glb"))
    raw_faces = len(mesh.faces)
    mesh = FloaterRemover()(mesh)
    mesh = DegenerateFaceRemover()(mesh)
    mesh = FaceReducer()(mesh, max_facenum=int(job["target_faces"]))
    mesh.export(os.path.join(out, "shape.glb"))
    report["stages"]["shape"] = {"seconds": round(time.time() - t0, 1), "raw_faces": raw_faces, "faces": len(mesh.faces),
                                 "vertices": len(mesh.vertices)}
    print("[worker] shape %s" % report["stages"]["shape"], flush=True)
    del pipe, mesh
    gc.collect()
    torch.cuda.empty_cache()

    # ---------------------------------------------------------------- texture
    t1 = time.time()
    try:
        from torchvision_fix import apply_fix
        apply_fix()
    except Exception:
        pass
    import textureGenPipeline as tgp
    from textureGenPipeline import Hunyuan3DPaintConfig, Hunyuan3DPaintPipeline

    class LanczosSuper:
        """2x Lanczos in place of RealESRGAN: keeps hard anime ink lines instead of hallucinating."""
        def __init__(self, _cfg):
            pass

        def __call__(self, img):
            return img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    tgp.imageSuperNet = LanczosSuper
    import huggingface_hub
    orig = huggingface_hub.snapshot_download
    huggingface_hub.snapshot_download = lambda repo_id, *a, **k: str(repo_id) if os.path.isdir(str(repo_id)) else orig(repo_id, *a, **k)
    conf = Hunyuan3DPaintConfig(max_num_view=int(job["views"]), resolution=512)
    conf.multiview_pretrained_path = weights
    conf.multiview_cfg_path = os.path.join(root, "hy3dpaint/cfgs/hunyuan-paint-pbr.yaml")
    conf.custom_pipeline = os.path.join(root, "hy3dpaint/hunyuanpaintpbr")
    conf.texture_size = int(job["texture_size"])
    conf.render_size = 1024
    paint = Hunyuan3DPaintPipeline(conf)
    paint(mesh_path=os.path.join(out, "shape.glb"), image_path=image_path,
          output_mesh_path=os.path.join(out, "textured.obj"), use_remesh=False, save_glb=False)
    report["stages"]["texture"] = {"seconds": round(time.time() - t1, 1)}
    report["files"] = sorted(f for f in os.listdir(out) if f.startswith(("shape", "textured")))
    print("[worker] texture %s" % report["stages"]["texture"], flush=True)
    json.dump(report, open(os.path.join(out, "worker_report.json"), "w"), indent=1, sort_keys=True)


if __name__ == "__main__":
    main(sys.argv[1])
