#!/usr/bin/env python3
"""Build Bistro from Blender data, or refresh just the Lua pack."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tools.prepare_source import extract

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / ".build/lua"
STAGE = BUILD / "bistro"
VERSION = "0.0.3"
ARCHIVE = "bistro-world.tar.zst"
RELEASE_ZIP = "bistro-world.zip"


def blender(executable, worker, *args):
    subprocess.run([executable, "-b", "--python-exit-code", "1", "--python", worker,
                    "--", *args], cwd=ROOT, check=True)


def prepare(args):
    build = ROOT / ".build" / args.preset
    build.mkdir(parents=True, exist_ok=True)
    extract(build)
    for action in ("preprocess", "bake", "denoise", "export"):
        if action == "denoise":
            blender(args.blender, ROOT / "tools/denoise_lightmaps.py", args.preset)
        else:
            blender(args.blender, ROOT / "tools/blender_pipeline.py", action, args.preset)


def author(folder):
    for name in ("init.lua", "thumbnail.jpg", "world.json"):
        shutil.copyfile(ROOT / "lua" / name, folder / name)
    shutil.copyfile(ROOT / "LICENSE.txt", folder / "LICENSE.txt")
    manifest = json.loads((folder / "world.json").read_text())
    if (manifest["id"], manifest["version"]) != ("bistro", VERSION):
        raise ValueError("Check the Bistro release ID and version")
    with (folder / "bistro.mesh").open("rb") as mesh:
        if mesh.read(4) != b"GFT1":
            raise ValueError("Expected GFT1")
    if not json.loads((folder / "camera.json").read_text())["views"]:
        raise ValueError("Missing camera views")


def pack_world(tools, output, *args):
    subprocess.run(["uv", "run", "--python", "3.14", tools / "pack_world.py", STAGE,
                    "--output", output, *args], check=True)


def pack_release(tools, output):
    """Write the GitHub release assets: a ZIP the install scripts can open, and its checksum."""
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        pack_world(tools, tmp, "--archive-name", RELEASE_ZIP)
        archive = Path(tmp) / RELEASE_ZIP
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        archive.replace(output / RELEASE_ZIP)
    (output / "SHA256SUMS").write_text(f"{digest}  {RELEASE_ZIP}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["prepare", "build", "pack", "all"])
    parser.add_argument("--graffitty", type=Path, default=os.getenv("GRAFFITTY_SOURCE"))
    parser.add_argument("--preset", choices=["preview", "production"], default="preview")
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--out", type=Path, default=ROOT / f"release/v{VERSION}/zstd")
    parser.add_argument("--release-out", type=Path, default=ROOT / f"release/v{VERSION}/github")
    args = parser.parse_args()
    if args.stage != "prepare" and not args.graffitty:
        parser.error("Set GRAFFITTY_SOURCE or pass --graffitty")
    if args.stage in ("prepare", "all"):
        prepare(args)
        if args.stage == "prepare":
            return
    tools = args.graffitty.resolve() / "tools"
    if args.stage in ("build", "all"):
        BUILD.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
            folder = Path(tmp) / "bistro"
            blender(args.blender, tools / "export_bistro.py", ROOT / "generated" / args.preset,
                    folder, "--world", ROOT / "world.tscn")
            author(folder)
            STAGE.mkdir(exist_ok=True)
            for file in folder.iterdir():
                file.replace(STAGE / file.name)
    if args.stage in ("pack", "all"):
        author(STAGE)
        pack_world(tools, args.out, "--archive-name", ARCHIVE, "--archive-url",
                   f"https://cdn.graffitty.com/worlds/bistro/v{VERSION}/{ARCHIVE}")
        path = args.out / "world.json"
        metadata = json.loads(path.read_text())
        dist = metadata["dist"]
        dist["url"] += "?sha256=" + dist["sha256"]
        path.write_text(json.dumps(metadata, indent=2) + "\n")
        pack_release(tools, args.release_out)


if __name__ == "__main__":
    main()
