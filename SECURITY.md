# Files from other people

Lumina opens files that somebody else may have made: hero packs in a game, models and recipes on your computer. This is what it guards against, and what it does not.

## Hero packs, in a running game

`LuminaHero.open` treats a pack as data. It refuses a file that

- is not a plain zip from its first byte to its last. The engine looks for its own archive format first, whatever a file is called, and that format may replace a game's scripts;
- holds anything but pictures, sounds, models, effects, JSON and YAML, or anything outside `heroes/<its id>/`.

Text in a pack is read by readers that cannot build objects, and a skill can start effects (`.efkefc`, `.efk`) from inside the game only, never a scene or a script.

What is left to you:

- **Who made it.** A pack is not signed. If players download packs, serve them over HTTPS and compare the SHA-256 that `pack-hero` prints. `hero.sound()` finds damage, not forgery: the list it checks is in the pack.
- **Whose name it bears.** A pack that calls itself by the id of a hero you already have replaces that hero. Compare `LuminaHero.look_into(file).id` with what you expect before opening.
- **Its size.** Nothing limits how large a picture or a model is. A pack made for the purpose can fill the memory or stop the game.
- **The decoders.** Pictures, models and effects go to Redot's and Effekseer's own readers. Keep both up to date.

## Models and recipes, on your computer

- YAML is read without objects. Ids in recipes may hold letters, digits, `_` and `-` only: they become file names and parts of remote commands.
- A `.gltf` may name pictures and buffers, nothing else, and a bundle can bring only its own files into a pack.
- Pictures that are PostScript inside are refused; Ghostscript is never started.
- A recipe says where its result is written (`output:`) and which pictures are read. Read one from a stranger as you would read a build script.
- `generate-moves --plugin file.py` runs that file. So do the programs your generators file names (`python:`). Never take either from somebody you do not trust.
- Model weights can carry code too, in the older `.pt`, `.bin` and `.ckpt` formats. Take them from their authors' pages, as `.safetensors` where there is a choice.
- ComfyUI has no password. Let it listen on `127.0.0.1`, and reach another computer through an SSH tunnel.

## Reporting

If you find a way round any of this, please use GitHub's private vulnerability report (Security, then "Report a vulnerability") and not a public issue.
