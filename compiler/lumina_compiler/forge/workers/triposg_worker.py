# SPDX-License-Identifier: MPL-2.0
"""Runs on the machine with TripoSG (MIT): cut-out pictures -> decimated meshes. triposg_worker.py job.json"""
import json
import os
import sys
import time


def surface(latents, vae, bounds, octree_depth=9, chunk=10000, **_):
    """TripoSG's own surface reader, point for point, but only the grid stays on the card: the original also sorts every point there, for an order that
    nothing uses, and so takes 12 GB for a moment where 5 are enough."""
    import numpy as np
    import torch
    from triposg.inference_utils import DiffDMC, extract_near_surface_volume_fn
    kind, card = latents.dtype, latents.device
    low, size = np.array(bounds[:3], float), np.array(bounds[3:], float) - np.array(bounds[:3], float)
    steps = [2 ** octree_depth]
    while steps[-1] // 2 >= 63:
        steps.append(steps[-1] // 2)
    first = round(steps[-1] / 4) * 4 - 1
    steps = [first * 2 ** i for i in range(len(steps))]
    vae.decoder.set_topk(False)

    def read(grid, where, n):
        origin, cell = (torch.tensor(v, dtype=torch.float32, device=card) for v in (low, size / n))
        for at in where.split(chunk):
            at = at.to(card).long()
            grid[at[:, 0], at[:, 1], at[:, 2]] = vae.decode(latents, (at * cell + origin).unsqueeze(0)).sample.reshape(-1).to(kind)

    def spots(grid):                                          # slab by slab, kept in main memory: at the finest step there are tens of millions
        return torch.cat([torch.nonzero(s > 0).to(torch.int16).cpu() + torch.tensor([i * 32, 0, 0], dtype=torch.int16) for i, s in enumerate(grid.split(32))])

    def grown(mask):
        return torch.nn.functional.max_pool3d(mask[None, None], 3, 1, 1)[0, 0]

    grid = torch.full((steps[0] + 1,) * 3, -10000.0, dtype=kind, device=card)
    read(grid, spots(torch.ones_like(grid)), steps[0])
    for n in steps[1:]:
        near = ((extract_near_surface_volume_fn(grid, 0.0) + (grid.abs() < 0.95)) > 0).to(kind)
        last = n == steps[-1]
        if not last:
            near = grown(grown(near))
        fine = torch.zeros((n + 1,) * 3, dtype=kind, device=card)
        at = torch.nonzero(near) * 2
        fine[at[:, 0], at[:, 1], at[:, 2]] = 1
        del near, at
        fine = grown(grown(fine)) if last else grown(fine)
        where = spots(fine)
        grid = fine.fill_(-10000.0)
        del fine
        read(grid, where, n)
    torch.cuda.empty_cache()
    grid[grid == -10000.0] = float("nan")
    sdf = (-grid / 2 ** octree_depth).to(torch.float32).contiguous()
    del grid
    v, f = DiffDMC(dtype=torch.float32).to(card)(sdf, deform=None, return_quads=False, normalize=False)
    return [((v.cpu().numpy() / 2 ** octree_depth * size + low).astype("f4"), np.ascontiguousarray(f.cpu().numpy()[:, ::-1]))]


def main():
    job = json.load(open(sys.argv[1]))
    sys.path[:0] = [job["model_root"], os.path.join(job["model_root"], "scripts")]
    import numpy as np
    import torch
    import triposg.pipelines.pipeline_triposg as triposg
    import trimesh
    from image_process import prepare_image

    pipe = triposg.TripoSGPipeline.from_pretrained(job["weights"]).to("cuda", torch.float16)
    small = torch.cuda.get_device_properties(0).total_memory < 11e9 or os.environ.get("LUMINA_SMALL_CARD") == "1"
    drew = [pipe.transformer, pipe.image_encoder_dinov2]

    def read(latents, vae, **how):
        for net in drew if small else ():                     # a small card holds the networks that draw, or the surface, not both
            net.to("cpu")
        torch.cuda.empty_cache()
        try:
            return surface(latents, vae, **how)
        finally:
            for net in drew:
                net.to("cuda")

    triposg.flash_extract_geometry = read
    report = []
    for item in job["items"]:
        t = time.time()
        # the cut-out brings its own alpha, so no background-removal network is loaded
        img = prepare_image(item["image"], bg_color=np.array([1.0, 1.0, 1.0]), rmbg_net=None)
        out = pipe(image=img, generator=torch.Generator(device="cuda").manual_seed(item["seed"]),
                   num_inference_steps=50, guidance_scale=7.0).samples[0]
        mesh = trimesh.Trimesh(out[0].astype("float32"), np.ascontiguousarray(out[1]))
        raw = len(mesh.faces)
        mesh = mesh.simplify_quadric_decimation(face_count=job["faces"])
        np.savez(item["out"], v=np.asarray(mesh.vertices, "f4"), f=np.asarray(mesh.faces, "i4"))
        report.append({"out": os.path.basename(item["out"]), "raw_faces": raw, "seconds": round(time.time() - t, 1)})
        print(json.dumps(report[-1]), flush=True)


main()
