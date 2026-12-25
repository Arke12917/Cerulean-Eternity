# The AssetBundle patches

An AssetBundle holds objects: the fields of a MonoBehaviour, the text of a TextAsset, textures, meshes. `patching/bundleedit.py` writes the changes to the objects that can be read as text into edit files (`.abpatch`), and applies them to **your own copy** of a bundle:

```
python -m patching.cli bundle-apply --bundle <your original bundle> --name <its file name> --target global --patches patches/assetbundle --out patched.ab [--donor <your CN copy of the bundle>]
python -m patching.cli bundle-compare --pack patched.ab --other <the bundle the server ships>
python -m patching.cli bundle-make --old <original> --new <patched> --name <file name> --targets global ios --number 5 --title "..." --out patches/assetbundle/005_x.abpatch [--donor <CN copy>]
```

A field edit is `= path => json` (set), `+ path => json` (put in a list at that index, or add a key) and `- path` (take out).
A TextAsset is named by its path in the bundle's container, which does not depend on how a build numbered its objects: `text-edit` changes one the bundle has, `text-take` replaces it with the donor's text and then edits it, `text-copy` adds one from the donor's text, and `text-add` adds one whose whole text is ours. A new TextAsset is entered in the container and the preload table.
An edit of a text is a list of line counts and new lines (`=3` keep three lines, `-1` leave one out, `+text` put a line in) with the sha256 of the text it starts from. **Nothing of the game's text is quoted**: only the new lines are in the file, and the hash refuses another build.
The **donor** is your own copy of the CN build's bundle. Most of the Global and iOS text tables are the CN tables, so they come from your files, not from this repository.

The bundle file `bundle-apply` writes is a UnityPy rewrite; the installer's bundle rebuild writes the container the game reads, so what is checked here is the objects (by container path where the container names them), not the container bytes.

## What is here

| file | what | clients | checked |
|---|---|---|---|
| `001_uimaindiy_scene_label.abpatch` | the Decoration screen's scene tab says "Scene" | Global, iOS | all 668 objects equal to the shipped bundle |
| `002_resourceconfig_resmap.abpatch` | the keys our added content needs in the resource map | Global, CN, iOS | all 3 objects equal |
| `003_text_tables.abpatch` | the text tables (`5d591fc0...ab`): the CN tables our content needs, with our translation, and our own tables (the training room, the boss challenge room) | Global and iOS (the same edits), CN (22 tables) | all 13,904 (Global, iOS) and 14,185 (CN) objects equal |
| `004_timeline_profiles_cn.abpatch` | two model profiles of the ultimate timelines (the Balalaika outfit models) | CN | all 496 objects equal |
| `005_florence_veil_cutout.abpatch` | Black Florence's veil material is an alpha-tested cut-out, so the lace is as visible in a fight as in the character viewer (`d8394b17...ab`, a material's fields) | Global, CN, iOS | all 505 objects equal to the shipped bundle, for each client |

## What is not here, and why

| patch (record number) | bundle | why it is not an edit file |
|---|---|---|
| #2 server address | `gameconfigs.prefab` | the address is the player's own server, written by `installer/addressfix.py` when the installer runs; it must not be in a public file |
| #5, Global and iOS part: the Florence ultimate effect | `0a8261c5...ab` | the shipped prefab has 48 objects the original does not (GameObjects, particle systems, renderers): the game's own art data, not text |
| #6 body bind poses, #7 hub voice `Audio` component | `32d85271...ab`, `5db6aa03...ab`, `cca5a5fd...ab` | a mesh (binary) and added components |
| #11 feedback icon, #12 title logo | `6b55645e...ab` and the logo bundles | textures: artwork, not text |
| the new prefabs of the Radiant skin, Florence's bundles | `7dd0aaf7...ab`, `957d54c2...ab` and others | new bundles, not edits |

These ship as data in the installer's `.bbp` files, built from the maker's own files. `bundleedit` adds TextAssets; it does not add other objects, because a new prefab is a copy of the game's own art data and writing it as text would put that data in this repository.
