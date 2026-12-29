# SPDX-License-Identifier: MPL-2.0
"""What lets a small graphics card do every step: the image service lets go before another model starts, whoever starts it."""
from lumina_compiler import drawn_creature, drawn_hair, hero_body
from PIL import Image
import pytest


def test_the_image_service_lets_go_before_another_model_starts(tmp_path, monkeypatch):
    asked = []

    class Service:
        def __init__(self, url, *_): self.url = url
        def free(self): asked.append(self.url)

    monkeypatch.setattr("lumina_compiler.forge.comfy.Comfy", Service)
    f = tmp_path / "generators.yaml"
    f.write_text("comfy: http://pictures\n")
    monkeypatch.setenv("LUMINA_GENERATORS", str(f))
    drawn_creature.far_run({}, [], "true", [tmp_path / "x"], "nothing")
    assert asked == ["http://pictures"]
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")
    with pytest.raises(Exception):                            # there is no such python; it was asked first
        hero_body.read({"a": tmp_path / "a.png"}, {"python": "/no/such/python", "pose_code": "", "pose_weights": ""})
    assert len(asked) == 2
    monkeypatch.delenv("LUMINA_GENERATORS")
    drawn_hair.release()                                      # no file, no service: nothing to ask, and no error
    assert len(asked) == 2
