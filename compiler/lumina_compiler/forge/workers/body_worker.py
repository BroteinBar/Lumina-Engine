# SPDX-License-Identifier: MPL-2.0
"""Joints of standing bodies, on the machine with the pose reader. Run by `lumina-compile make-hero`.

    body_worker.py job.json OUT.npz      job: {models: {pose_code, pose_weights}, pictures: {name: file}}"""
import json
import os
import sys

import numpy as np

job = json.load(open(sys.argv[1]))
sys.path.insert(0, job["models"]["pose_code"])
import cv2  # noqa: E402
import torch  # noqa: E402
from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body  # noqa: E402

w = job["models"]["pose_weights"]
model, cfg = load_sam_3d_body(os.path.join(w, "model.ckpt"), device="cuda" if torch.cuda.is_available() else "cpu",
                              mhr_path=os.path.join(w, "assets", "mhr_model.pt"))
read = SAM3DBodyEstimator(sam_3d_body_model=model, model_cfg=cfg, human_detector=None, human_segmentor=None, fov_estimator=None)
out = {}
for name, f in job["pictures"].items():
    im = cv2.cvtColor(cv2.imread(f), cv2.COLOR_BGR2RGB)
    page = np.median(im[:20].reshape(-1, 3), 0)
    ys, xs = np.nonzero(np.linalg.norm(im - page, axis=-1) > 40)
    v = read.process_one_image(im, bboxes=np.array([[xs.min(), ys.min(), xs.max(), ys.max()]], float), inference_type="full")[0]["pred_keypoints_2d"]
    out[name] = v.cpu().numpy() if torch.is_tensor(v) else np.asarray(v)
np.savez(sys.argv[2], **out)
