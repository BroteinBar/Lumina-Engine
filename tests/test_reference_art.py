# SPDX-License-Identifier: MPL-2.0
"""draw-art: every picture is asked for in full, a creature is never asked for as a person, and pictures that exist are kept."""
import json

import pytest
import yaml

from lumina_compiler import reference_art as ra
from lumina_compiler.forge import comfy
from lumina_compiler.schemas import ManifestError

WHO = {"version": 1, "id": "someone", "who": "a tall man", "wears": "a green coat", "back": "The coat is plain"}


@pytest.fixture
def asked(monkeypatch):
    seen = []

    class Fake:
        def __init__(self, url):
            pass

        def upload_image(self, data, name):
            return name

        def run(self, wf):
            seen.append(wf)
            return [b"picture"]
    monkeypatch.setattr(comfy, "Comfy", Fake)
    return seen


def recipe(tmp_path, **change):
    p = tmp_path / "art.yaml"
    p.write_text(yaml.safe_dump({**WHO, **change}))
    return str(p)


def test_fronts_come_from_words_alone_and_the_rest_from_the_one_chosen(tmp_path, asked):
    out = tmp_path / "art"
    ra.draw(recipe(tmp_path), str(out), {}, seeds=2)
    assert len(asked) == 2 and all("8" not in w and "images.image_1" not in w["4"]["inputs"] for w in asked)
    ra.draw(recipe(tmp_path), str(out), {}, seeds=2, front=2)
    assert len(asked) == 8 and all(w["4"]["inputs"]["images.image_1"] == ["8", 0] for w in asked[2:])
    note = json.loads((out / "art.json").read_text())
    assert note["front"] == 2 and len(note["pictures"]) == 8 and "The coat is plain." in note["pictures"]["back_1"]["prompt"]
    ra.draw(recipe(tmp_path), str(out), {}, seeds=2, front=2)
    assert len(asked) == 8                                    # nothing drawn twice


def test_a_creature_is_never_called_a_person(tmp_path):
    words = ra.prompts(ra.load(recipe(tmp_path, body="It stands on four legs")))
    assert set(words) == {"front", "quarter", "head_on", "behind", "above"} and not any("person" in w for w in words.values())


def test_mistakes_are_named(tmp_path):
    with pytest.raises(ManifestError, match="hat"):
        ra.load(recipe(tmp_path, hat="red"))
    with pytest.raises(ManifestError, match="wears"):
        ra.load(recipe(tmp_path, wears=""))
