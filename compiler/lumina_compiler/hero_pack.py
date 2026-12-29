# SPDX-License-Identifier: MPL-2.0
"""lumina-compile pack-hero: a finished hero as one file a game can download and open while it runs.

    lumina-compile pack-hero hero.pack.yaml --out ilka.zip [--target mobile]

hero.pack.yaml names what belongs to the hero; paths are relative to it:

    version: 1
    id: ilka
    name: Ilka
    pack: 3                              # this hero's own version: raise it when you ship a change
    license: ../LICENSE.md               # a text file, or the words themselves: what others may do with it. It travels in hero.json
    character: bundle                    # the compiled character
    attachments: [../ilka/hair]        # more it wears: a hat, a plate. What the character's own recipe names, its hair first of all, comes along by itself
    weapon: ../ilka/weapon
    style: light_quick
    idle: {move: idle_commanding, after_action: true}
    skills:
      three_cuts:      {play: plays/three_cuts.yaml, motions: motions}
      crosswind: {motions: motions, endings: {falls: plays/falls.yaml, survives: plays/survives.yaml}}

Everything these need goes in: the clips the skills use, their effects with their textures, and only the pictures the character really has.
Inside, every path starts with res://heroes/<id>/, so two heroes never touch each other. In the game:

    var hero := LuminaHero.open("user://heroes/ilka.zip")
    hero.enter(stage, "left_0")
    hero.play(stage, "crosswind", {"target": "right_0", "ending": "falls"})
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set

from . import __version__
from . import levels
from .schemas import ManifestError, load_yaml, loads_yaml

FORMAT = 1
KNOWN = {"version", "id", "name", "pack", "character", "attachments", "weapon", "style", "idle", "skills", "notes", "license"}
PICTURE = {"full": None, "desktop": 2048, "mobile": 1024, "high": 2048, "medium": levels.PICTURE["medium"], "low": levels.PICTURE["low"]}   # longest side
BINARY = {".png", ".jpg", ".jpeg", ".webp", ".ogg", ".mp3"}      # packed hard already


def load(path: str) -> Dict[str, Any]:
    m, where = load_yaml(path), str(path)
    if not isinstance(m, dict) or m.get("version") != 1:
        raise ManifestError("%s: expected a version 1 hero pack" % where)
    if set(m) - KNOWN:
        raise ManifestError("%s: unknown field %s (known: %s)" % (where, ", ".join(sorted(set(m) - KNOWN)), ", ".join(sorted(KNOWN))))
    if not re.fullmatch(r"[a-z][a-z0-9_]*", str(m.get("id", ""))):
        raise ManifestError("%s: id: small letters, digits and _ only; it is the hero's folder in the game" % where)
    if type(m.get("pack", 1)) is not int or m.get("pack", 1) < 1:
        raise ManifestError("%s: pack is this hero's version, a whole number from 1" % where)
    if not isinstance(m.get("character"), str):
        raise ManifestError("%s: needs `character`, the compiled bundle" % where)
    if not isinstance(m.get("skills", {}), dict):
        raise ManifestError("%s: skills: {name: {play: file, motions: folder}}" % where)
    for k, s in (m.get("skills") or {}).items():
        if not isinstance(s, dict) or set(s) - {"play", "endings", "motions"} or ("play" in s) == ("endings" in s) or not isinstance(s.get("motions"), str):
            raise ManifestError("%s: skills.%s: either `play: file` or `endings: {name: file}`, and `motions: folder`" % (where, k))
    m["_dir"] = Path(path).resolve().parent
    return m


def words(value: Any) -> Set[str]:
    """Every string anywhere in some data."""
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return set().union(*(words(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(words(v) for v in value)) if value else set()
    return set()


def _within(rel: str) -> bool:
    """Stays in the folder it is read from? A bundle made by somebody else must not fetch private files into a pack."""
    return not Path(rel).is_absolute() and ".." not in Path(rel).parts


def plain(play: bytes) -> bytes:
    return (json.dumps(loads_yaml(play.decode()), ensure_ascii=False, allow_nan=False, separators=(", ", ": ")) + "\n").encode()


def used_by_effect(data: bytes) -> List[str]:
    """The files an Effekseer effect asks for, relative to it. It stores its names as UTF-16, at any offset."""
    out = set()
    for start in (0, 1):
        text = data[start:len(data) - (len(data) - start) % 2].decode("utf-16-le", "replace")
        out |= set(re.findall(r"[A-Za-z0-9_\-./ ]+\.(?:png|jpg|efkmat|efkmodel|efkcurve|wav|ogg)", text))
    return sorted(out)


class Packer:
    def __init__(self, m: Dict[str, Any], project: Path, cap: Optional[int]):
        self.m, self.project, self.cap = m, project, cap
        self.home = "res://heroes/%s/" % m["id"]
        self.files: Dict[str, bytes] = {}
        self.missing: List[str] = []
        self.effects: Dict[str, str] = {}                     # packed -> as the skill named it: its flames are drawn by lot from that name

    def at(self, rel: str) -> Path:
        return (self.m["_dir"] / rel).resolve()

    def take(self, src: Path, name: str) -> bool:
        if not src.is_file():
            self.missing.append(str(src))
            return False
        data = src.read_bytes()
        if self.cap and src.suffix.lower() in (".png", ".jpg", ".jpeg") and src.stem.endswith("_albedo"):
            data = self.smaller(data, src.suffix.lower())
        if self.files.get(name, data) != data:
            raise ManifestError("pack-hero: %s: another file of that name, with something else in it, is in the pack already; rename one" % src)
        self.files[name] = data
        return True

    def smaller(self, data: bytes, kind: str) -> bytes:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        if max(im.size) <= self.cap:
            return data
        im = im.convert("RGBA" if kind == ".png" else "RGB")
        im.thumbnail((self.cap, self.cap), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "PNG" if kind == ".png" else "JPEG", **({} if kind == ".png" else {"quality": 95}))
        return buf.getvalue()

    def bundle(self, rel: str, name: str, manifests: tuple) -> Dict[str, Any]:
        """A compiled bundle: its description, and the files the description names."""
        src = self.at(rel)
        head = next((f for f in manifests if (src / f).is_file()), None)
        if head is None:
            raise ManifestError("pack-hero: %s: no %s in it; is it a compiled bundle?" % (src, " or ".join(manifests)))
        d = json.loads((src / head).read_text())
        if head == "lumina_rig.json":
            d["attachments"] = []                             # the pack puts them on: the paths of the machine that compiled them mean nothing here
        once: Dict[str, str] = {}                             # a left and a right cuff carry one and the same picture
        same: Dict[str, str] = {}
        for w in sorted(words(d)):
            if "." in w and len(w) < 200 and "\n" not in w and _within(w) and (src / w).is_file():
                self.take(src / w, "%s/%s" % (name, w))
                b = self.files["%s/%s" % (name, w)]
                k = hashlib.sha256(b).hexdigest() + Path(w).suffix
                if k in once and Path(w).suffix.lower() in BINARY:
                    same[w] = once[k]
                    del self.files["%s/%s" % (name, w)]
                else:
                    once[k] = w

        def told(v):
            return {k: told(x) for k, x in v.items()} if isinstance(v, dict) else [told(x) for x in v] if isinstance(v, list) else same.get(v, v) if isinstance(v, str) else v
        self.files["%s/%s" % (name, head)] = (json.dumps(told(d), indent=1, sort_keys=True) + "\n").encode()
        for f in ("face_portrait.json",):
            if (src / f).is_file():
                self.take(src / f, "%s/%s" % (name, f))
        for f in sorted((src / "moves").glob("*.json")) if (src / "moves").is_dir() else []:
            self.take(f, "%s/moves/%s" % (name, f.name))
        return d

    def effect(self, path: str) -> str:
        src = self.project / path[len("res://"):] if path.startswith("res://") else self.at(path)
        name = "fx/" + src.name
        if self.take(src, name):
            for w in used_by_effect(self.files[name]):
                if not _within(w):
                    raise ManifestError("pack-hero: %s uses %s, outside its own folder: a pack cannot hold that" % (src, w))
                self.take(src.parent / w, "fx/" + w)
        self.effects.setdefault(name, path)
        return self.home + name

    def play(self, rel: str, motions: str, name: str) -> Dict[str, Any]:
        """A staged skill, with the clips it plays and its effects taken along."""
        src = self.at(rel)
        if not src.is_file():
            raise ManifestError("pack-hero: no skill at %s" % src)
        text = src.read_text()
        d = load_yaml(str(src))
        clips = set()

        def walk(v):
            if isinstance(v, dict):
                for k, x in v.items():
                    if k == "clip" and isinstance(x, str):
                        clips.add(x)
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(d)
        for c in sorted(clips):
            self.take(self.at(motions) / (c + ".lumina_motion.json"), "motions/%s.lumina_motion.json" % c)
        packed = {}
        for w in sorted(words(d)):
            if w.endswith((".efkefc", ".efk")):
                packed[w] = self.effect(w)
            elif w.startswith("res://") and not w.startswith("res://addons/"):
                if not _within(w[len("res://"):]):
                    raise ManifestError("pack-hero: %s names %s, outside the project" % (src, w))
                f = self.project / w[len("res://"):]
                if self.take(f, "media/" + f.name):
                    packed[w] = self.home + "media/" + f.name
        if packed:                                            # all at once and the longest first: one name may be the beginning of another
            text = re.sub("|".join(re.escape(w) for w in sorted(packed, key=len, reverse=True)), lambda m: packed[m[0]], text)
        self.files["skills/%s.yaml" % name] = text.encode()
        return {"seconds": round(float(d.get("duration_ticks", 0)) / 60, 2), "hits": hits(d)}


def hits(play: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What a game needs to know of a skill's hits: when each lands, its part of the damage, and what it does to the target: how it is
    taken, how many metres it pushes, and on which one the target dies if it dies (`fatal`: the marked hit, else the last)."""
    found = sorted((e for e in (play.get("tracks") or {}).get("events") or [] if e.get("type") == "hit_frame"), key=lambda e: e["t"])
    marked = [e for e in found if e.get("fatal")] or found[-1:]
    return [{"tick": int(e["t"]), **{k: e[k] for k in ("id", "share", "attack") if k in e}, "reaction": e.get("target_reaction", "none"),
             "knockback": float(e.get("knockback", 1.0)), "fatal": e is marked[0]} for e in found]


def pack_levels(recipe: str, out: str, project: Optional[str] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """The three files a game offers: name_high.zip, name_medium.zip and name_low.zip, from the one finished hero."""
    name = Path(out)
    return {k: pack(recipe, str(name.with_name("%s_%s%s" % (name.stem, k, name.suffix or ".zip"))), project, k, log) for k in ("high", "medium", "low")}


def pack(recipe: str, out: str, project: Optional[str] = None, target: str = "desktop", log: Callable[[str], None] = print) -> Dict[str, Any]:
    if recipe.lower().endswith(".zip"):
        return lower(recipe, out, target, log)
    m = load(recipe)
    here = Path(project).resolve() if project else Path(__file__).resolve().parents[2] / "project"
    p = Packer(m, here, None if target in levels.BUDGET else PICTURE[target])
    p.bundle(m["character"], "character", ("lumina_rig.json",))
    worn = []
    for i, a in enumerate(m.get("attachments") or []):
        d = p.bundle(a, "worn_%d" % i, ("attachment_bundle.json",))
        worn.append({"slot": d.get("slot"), "bundle": "worn_%d" % i})
    home = p.at(m["character"])
    for a in json.loads((home / "lumina_rig.json").read_text()).get("attachments") or []:      # what its own recipe put on, unless this one names another for the place
        if a.get("slot") in [w["slot"] for w in worn]:
            continue
        there = Path(home, str(a.get("bundle", ""))).resolve()
        if not (there / "attachment_bundle.json").is_file():
            log("[lumina] warning: pack-hero: the %s it wears is not at %s; it is packed without" % (a.get("slot", "attachment"), there))
            continue
        d = p.bundle(str(there), "worn_%d" % len(worn), ("attachment_bundle.json",))
        worn.append({"slot": d.get("slot"), "bundle": "worn_%d" % (len(worn))})
    if m.get("weapon"):
        p.bundle(m["weapon"], "weapon", ("weapon_bundle.json",))
    skills: Dict[str, Any] = {}
    for k, s in (m.get("skills") or {}).items():
        plays = s["endings"] if "endings" in s else {"": s["play"]}
        skills[k] = {"endings": {e: dict(p.play(f, s["motions"], k + ("_" + e if e else "")), play="skills/%s.yaml" % (k + ("_" + e if e else ""))) for e, f in plays.items()}}
    if p.missing:
        raise ManifestError("pack-hero: %d files are missing, so nothing was written:\n  %s" % (len(p.missing), "\n  ".join(sorted(set(p.missing))[:20])))
    style = m.get("style")
    moves = [f for f in p.files if f.startswith("character/moves/")]
    idle = (m.get("idle") or {}).get("move") if isinstance(m.get("idle"), dict) else None
    own, styled = ("character/moves/%s%s.lumina_motion.json" % (idle, e) for e in ("", "__%s" % style))
    if style and own in p.files and styled not in p.files:    # an idle that came out of an attack is this hero's own, in whatever style
        p.files[styled] = p.files[own]
    if style and moves and not any(f.endswith("__%s.lumina_motion.json" % style) for f in moves):
        raise ManifestError("pack-hero: the character has no moves in the style '%s'" % style)
    if isinstance(m.get("idle"), dict) and style and "character/moves/%s__%s.lumina_motion.json" % (m["idle"].get("move"), style) not in p.files:
        raise ManifestError("pack-hero: its idle '%s' was never made in the style '%s' (generate-moves makes it), and it would stand like a stranger" % (m["idle"].get("move"), style))
    said = m.get("license") or ""
    if not isinstance(said, str):
        raise ManifestError("pack-hero: license: a text file, or the words themselves")
    if said.endswith((".md", ".txt")):
        if not (Path(recipe).parent / said).is_file():
            raise ManifestError("pack-hero: no license file %s" % said)
        said = (Path(recipe).parent / said).read_text(encoding="utf-8")
    head = {"format": FORMAT, "license": said, "id": m["id"], "name": m.get("name", m["id"]), "pack": m.get("pack", 1), "made_with": __version__, "target": target, "character": "character",
            "attachments": worn, "weapon": "weapon" if m.get("weapon") else "", "style": style or "", "idle": m.get("idle") or {}, "skills": skills,
            "effects": dict(sorted(p.effects.items())),
            "pictures": sorted(f for f in p.files if f.startswith("fx/") and f.lower().endswith((".png", ".jpg")))}
    return _finish(p.files, head, out, target, log)


def _finish(files: Dict[str, bytes], head: Dict[str, Any], out: str, target: str, log: Callable[[str], None]) -> Dict[str, Any]:
    """Bring the files to the level asked for, list them, and write the one file."""
    for f in files:
        if f.startswith("skills/") and f.endswith(".yaml"):   # still YAML, in the one spelling that the engine reads at once and not in a tenth of a second
            files[f] = plain(files[f])
    for f in [f for f in files if f.count("/") == 1 and f.endswith(".json")]:
        d = json.loads(files[f])
        if isinstance(d, dict) and isinstance(d.get("materials"), list) and d.get("model_file"):
            model = "%s/%s" % (f.split("/")[0], d["model_file"])
            files[model] = levels.without_pictures(files[model], {m.get("name") for m in d["materials"] if m.get("albedo_texture")})
    level = None
    if target in levels.BUDGET:                               # painted from the full pictures, so those come down last
        level = levels.reduce(files, target)
        small = Packer({"id": head["id"]}, Path(), PICTURE[target])
        for f in files:
            if Path(f).suffix.lower() in (".png", ".jpg", ".jpeg") and Path(f).stem.endswith("_albedo"):
                files[f] = small.smaller(files[f], Path(f).suffix.lower())
    head = dict(head, target=target, files={f: hashlib.sha256(b).hexdigest() for f, b in sorted(files.items())})
    files["hero.json"] = (json.dumps(head, indent=1, sort_keys=True) + "\n").encode()
    dest = Path(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with zipfile.ZipFile(part, "w") as z:                     # the same hero gives the same file, byte for byte: a patch server can tell
        for f, b in sorted(files.items()):
            i = zipfile.ZipInfo("heroes/%s/%s" % (head["id"], f), (1980, 1, 1, 0, 0, 0))
            i.compress_type = zipfile.ZIP_STORED if Path(f).suffix.lower() in BINARY else zipfile.ZIP_DEFLATED
            i.external_attr = 0o644 << 16
            z.writestr(i, b)
    part.replace(dest)
    done = {"id": head["id"], "pack": head["pack"], "file": str(dest), "bytes": dest.stat().st_size, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(), "files": len(files),
            "skills": {k: sorted(v["endings"]) for k, v in head["skills"].items()}, "effects": len(head["effects"])}
    if level:
        done["level"] = level
    log("[lumina] pack-hero: %s, %.1f MB, %d files" % (dest.name, done["bytes"] / 1e6, done["files"]))
    return done


def lower(finished: str, out: str, target: str, log: Callable[[str], None] = print) -> Dict[str, Any]:
    """A level from a hero that is packed already (`--target full`), where its sources are no longer at hand."""
    with zipfile.ZipFile(finished) as z:
        head = next((n for n in z.namelist() if re.fullmatch(r"heroes/[a-z0-9_]+/hero\.json", n)), None)
        if head is None:
            raise ManifestError("pack-hero: %s holds no hero" % finished)
        home = head[:-len("hero.json")]
        files = {n[len(home):]: z.read(n) for n in z.namelist() if n.startswith(home) and n != head and not n.endswith("/")}
        about = json.loads(z.read(head))
    if about.get("target") != "full":
        raise ManifestError("pack-hero: %s was packed as '%s': a level is made from a hero packed with --target full" % (finished, about.get("target")))
    if target not in levels.BUDGET:
        small = Packer({"id": about["id"]}, Path(), PICTURE[target])
        files = {f: small.smaller(b, Path(f).suffix.lower()) if small.cap and Path(f).suffix.lower() in (".png", ".jpg", ".jpeg") and Path(f).stem.endswith("_albedo") else b
                 for f, b in files.items()}
    return _finish(files, about, out, target, log)
