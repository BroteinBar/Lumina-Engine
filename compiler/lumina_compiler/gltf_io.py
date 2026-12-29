# SPDX-License-Identifier: MPL-2.0
"""Binary glTF 2.0 (.glb / .vrm) reading and deterministic writing.

Reading turns every accessor into a dense numpy array (strides, normalized integers and sparse
accessors resolved). Writing never patches the source buffer: it rebuilds one tightly packed,
4-byte aligned BIN chunk from arrays in a fixed order and serialises the JSON with sorted keys, so
the same input always produces the same bytes.
"""
from __future__ import annotations

import json
import os
import struct
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote

import numpy as np

GLB_MAGIC = b"glTF"
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963

COMPONENT_DTYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
DTYPE_COMPONENTS = {np.dtype(v): k for k, v in COMPONENT_DTYPES.items()}
TYPE_SIZES = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
SIZE_TYPES = {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4", 16: "MAT4"}


class GltfError(ValueError):
    pass


def _beside(base: str, uri: str) -> str:
    """The file a .gltf names. Only pictures and buffers: what it names ends up in the hero, and must not be a private file of whoever imports it."""
    rel = unquote(uri)
    if ":" in rel or rel.startswith(("/", "\\")) or not rel.lower().endswith((".bin", ".png", ".jpg", ".jpeg", ".webp", ".ktx2")):
        raise GltfError("the model names %r, which is no picture or buffer beside it" % uri)
    return os.path.normpath(os.path.join(base, rel))


class Gltf:
    """An in-memory glTF document: the JSON tree plus the raw BIN chunk."""

    def __init__(self, doc: Dict[str, Any], bin_chunk: bytes = b""):
        self.doc = doc
        self.bin = bytes(bin_chunk)
        # image index -> raw bytes, for .gltf files whose images live in external uri files
        self._external_images: Dict[int, bytes] = {}

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, path: str) -> "Gltf":
        with open(path, "rb") as fh:
            data = fh.read()
        if len(data) >= 20 and data[:4] == GLB_MAGIC:
            return cls.from_bytes(data)
        return cls._load_gltf_json(path, data)

    @classmethod
    def _load_gltf_json(cls, path: str, data: bytes) -> "Gltf":
        """Text .gltf: resolve external buffers (file paths and data: URIs) into one merged BIN
        chunk (bufferViews rebased onto buffer 0) and cache external image bytes."""
        import base64
        doc = json.loads(data.decode("utf-8"))
        if not isinstance(doc, dict):
            raise GltfError("gltf document is not a JSON object")
        base = os.path.dirname(os.path.abspath(path))
        chunks: List[bytes] = []
        offset = 0
        for bi, buf in enumerate(doc.get("buffers", [])):
            uri = buf.get("uri")
            if uri is None:
                raise GltfError("buffer %d has no uri (a .gltf must reference its data)" % bi)
            if uri.startswith("data:"):
                payload = base64.b64decode(uri.partition(",")[2])
            else:
                with open(_beside(base, uri), "rb") as fh:
                    payload = fh.read()
            declared = buf.get("byteLength")
            if declared is not None and len(payload) != declared:
                raise GltfError("buffer %d: %d bytes on disk, %d declared" % (bi, len(payload), declared))
            for v in doc.get("bufferViews", []):
                if v.get("buffer", 0) == bi:
                    v["byteOffset"] = v.get("byteOffset", 0) + offset
                    v["buffer"] = 0
            chunks.append(payload)
            offset += len(payload)
        g = cls(doc, b"".join(chunks))
        for ii, img in enumerate(doc.get("images", [])):
            uri = img.get("uri")
            if uri is None:
                continue
            if uri.startswith("data:"):
                g._external_images[ii] = base64.b64decode(uri.partition(",")[2])
            else:
                with open(_beside(base, uri), "rb") as fh:
                    g._external_images[ii] = fh.read()
        return g

    @classmethod
    def from_bytes(cls, data: bytes) -> "Gltf":
        if len(data) < 20 or data[:4] != GLB_MAGIC:
            raise GltfError("not a binary glTF (.glb/.vrm) file")
        _magic, version, length = struct.unpack_from("<4sII", data, 0)
        if version != 2:
            raise GltfError("unsupported glTF container version %d" % version)
        if length > len(data):
            raise GltfError("truncated glb: header says %d bytes, got %d" % (length, len(data)))
        offset = 12
        doc = None
        bin_chunk = b""
        while offset + 8 <= length:
            chunk_len, chunk_type = struct.unpack_from("<II", data, offset)
            body = data[offset + 8: offset + 8 + chunk_len]
            if chunk_type == CHUNK_JSON:
                doc = json.loads(body.decode("utf-8"))
            elif chunk_type == CHUNK_BIN and not bin_chunk:
                bin_chunk = body
            offset += 8 + chunk_len
        if doc is None:
            raise GltfError("glb has no JSON chunk")
        return cls(doc, bin_chunk)

    # ------------------------------------------------------------- accessors
    def buffer_view_bytes(self, view_index: int) -> bytes:
        view = self.doc["bufferViews"][view_index]
        if view.get("buffer", 0) != 0:
            raise GltfError("only the GLB-embedded buffer 0 is supported")
        start = view.get("byteOffset", 0)
        return self.bin[start: start + view["byteLength"]]

    def read_accessor(self, index: int) -> np.ndarray:
        """Dense accessor data as an array of shape (count, components) (or (count,) for SCALAR).

        Normalized integer accessors are converted to float32 in [0,1] / [-1,1]."""
        acc = self.doc["accessors"][index]
        dtype = np.dtype(COMPONENT_DTYPES[acc["componentType"]])
        ncomp = TYPE_SIZES[acc["type"]]
        count = acc["count"]
        if "bufferView" in acc:
            view = self.doc["bufferViews"][acc["bufferView"]]
            raw = self.buffer_view_bytes(acc["bufferView"])
            elem = dtype.itemsize * ncomp
            stride = view.get("byteStride", 0) or elem
            base = acc.get("byteOffset", 0)
            if stride == elem:
                arr = np.frombuffer(raw, dtype=dtype, count=count * ncomp, offset=base).reshape(count, ncomp)
            else:
                rows = [np.frombuffer(raw, dtype=dtype, count=ncomp, offset=base + i * stride) for i in range(count)]
                arr = np.stack(rows) if rows else np.zeros((0, ncomp), dtype)
            arr = arr.copy()
        else:
            arr = np.zeros((count, ncomp), dtype=dtype)
        sparse = acc.get("sparse")
        if sparse:
            n = sparse["count"]
            idx_info = sparse["indices"]
            idx_dtype = np.dtype(COMPONENT_DTYPES[idx_info["componentType"]])
            idx_raw = self.buffer_view_bytes(idx_info["bufferView"])
            idx = np.frombuffer(idx_raw, dtype=idx_dtype, count=n, offset=idx_info.get("byteOffset", 0))
            val_info = sparse["values"]
            val_raw = self.buffer_view_bytes(val_info["bufferView"])
            vals = np.frombuffer(val_raw, dtype=dtype, count=n * ncomp, offset=val_info.get("byteOffset", 0))
            arr[idx.astype(np.int64)] = vals.reshape(n, ncomp)
        if acc.get("normalized") and dtype.kind in "iu":
            info = np.iinfo(dtype)
            arr = arr.astype(np.float32) / float(info.max)
            if dtype.kind == "i":
                arr = np.maximum(arr, -1.0)
        if ncomp == 1:
            arr = arr.reshape(count)
        return arr

    # ----------------------------------------------------------------- helpers
    def node_parents(self) -> Dict[int, int]:
        parents: Dict[int, int] = {}
        for i, node in enumerate(self.doc.get("nodes", [])):
            for c in node.get("children", []):
                parents[c] = i
        return parents

    def node_local_matrix(self, index: int) -> np.ndarray:
        return node_local_matrix(self.doc["nodes"][index])

    def node_world_matrices(self) -> List[np.ndarray]:
        nodes = self.doc.get("nodes", [])
        parents = self.node_parents()
        world: List[Optional[np.ndarray]] = [None] * len(nodes)

        def solve(i: int) -> np.ndarray:
            if world[i] is None:
                local = node_local_matrix(nodes[i])
                p = parents.get(i)
                world[i] = local if p is None else solve(p) @ local
            return world[i]  # type: ignore[return-value]

        for i in range(len(nodes)):
            solve(i)
        return [w for w in world]  # type: ignore[misc]

    def image_bytes(self, image_index: int) -> Tuple[bytes, str]:
        img = self.doc["images"][image_index]
        if image_index in self._external_images:
            return self._external_images[image_index], img.get("mimeType", "image/png")
        if "bufferView" not in img:
            raise GltfError("external image URIs are not supported (image %d)" % image_index)
        return self.buffer_view_bytes(img["bufferView"]), img.get("mimeType", "image/png")


# ---------------------------------------------------------------------------- math helpers

def quat_to_matrix(q) -> np.ndarray:
    x, y, z, w = [float(v) for v in q]
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)


def node_local_matrix(node: Dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4)
    s = np.array(node.get("scale", [1, 1, 1]), dtype=np.float64)
    r = quat_to_matrix(node.get("rotation", [0, 0, 0, 1]))
    m[:3, :3] = r * s[None, :]
    m[:3, 3] = node.get("translation", [0, 0, 0])
    return m


# ---------------------------------------------------------------------------- writing

class GlbBuilder:
    """Builds a fresh, deterministic GLB from a JSON tree whose binary payloads are supplied as
    numpy arrays (accessors) and raw bytes (images).

    Usage: ``acc = builder.add_accessor(array, target=ARRAY_BUFFER)`` returns the new accessor
    index; ``builder.add_image_bytes(png, mime)`` returns a new bufferView index."""

    def __init__(self):
        self._chunks: List[bytes] = []
        self._offset = 0
        self.buffer_views: List[Dict[str, Any]] = []
        self.accessors: List[Dict[str, Any]] = []

    def _append(self, payload: bytes, target: Optional[int] = None) -> int:
        pad = (-self._offset) % 4
        if pad:
            self._chunks.append(b"\x00" * pad)
            self._offset += pad
        view: Dict[str, Any] = {"buffer": 0, "byteOffset": self._offset, "byteLength": len(payload)}
        if target is not None:
            view["target"] = target
        self._chunks.append(payload)
        self._offset += len(payload)
        self.buffer_views.append(view)
        return len(self.buffer_views) - 1

    def add_accessor(self, array: np.ndarray, target: Optional[int] = None, normalized: bool = False,
                     with_bounds: bool = False, type_override: Optional[str] = None) -> int:
        arr = np.ascontiguousarray(array)
        if arr.dtype == np.float64:
            arr = arr.astype(np.float32)
        if arr.dtype == np.int64 or arr.dtype == np.int32:
            arr = arr.astype(np.uint32)
        if arr.ndim == 1:
            ncomp = 1
        else:
            ncomp = arr.shape[1]
        count = arr.shape[0]
        acc: Dict[str, Any] = {
            "componentType": DTYPE_COMPONENTS[arr.dtype],
            "count": int(count),
            "type": type_override or SIZE_TYPES[ncomp],
        }
        if normalized:
            acc["normalized"] = True
        if count:
            acc["bufferView"] = self._append(arr.tobytes(), target)
            acc["byteOffset"] = 0
        if with_bounds and count:
            flat = arr.reshape(count, -1)
            acc["min"] = [_num(v) for v in flat.min(axis=0)]
            acc["max"] = [_num(v) for v in flat.max(axis=0)]
        self.accessors.append(acc)
        return len(self.accessors) - 1

    def add_bytes(self, payload: bytes) -> int:
        return self._append(payload, None)

    def finish(self, doc: Dict[str, Any]) -> bytes:
        doc = dict(doc)
        doc["accessors"] = self.accessors
        doc["bufferViews"] = self.buffer_views
        pad = (-self._offset) % 4
        if pad:
            self._chunks.append(b"\x00" * pad)
            self._offset += pad
        doc["buffers"] = [{"byteLength": self._offset}] if self._offset else []
        if not self._offset:
            doc.pop("buffers")
        return encode_glb(doc, b"".join(self._chunks))


def _num(v):
    f = float(v)
    if f.is_integer() and abs(f) < 2 ** 31:
        return int(f)
    return float(np.float32(f))


def encode_glb(doc: Dict[str, Any], bin_chunk: bytes) -> bytes:
    json_bytes = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    json_bytes += b" " * ((-len(json_bytes)) % 4)
    bin_bytes = bin_chunk + b"\x00" * ((-len(bin_chunk)) % 4)
    total = 12 + 8 + len(json_bytes) + (8 + len(bin_bytes) if bin_bytes else 0)
    out = [struct.pack("<4sII", GLB_MAGIC, 2, total), struct.pack("<II", len(json_bytes), CHUNK_JSON), json_bytes]
    if bin_bytes:
        out += [struct.pack("<II", len(bin_bytes), CHUNK_BIN), bin_bytes]
    return b"".join(out)
