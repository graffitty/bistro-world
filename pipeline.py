#!/usr/bin/env python3
"""Official NVIDIA FBX -> Blender Cycles diffuse lightmaps -> Godot scenery.

    python3 pipeline.py all --graffitty <path> --preset preview
    python3 pipeline.py pack --graffitty <path>   # -> dist/bistro.pck, bistro.json
    python3 pipeline.py test --graffitty <path>   # headless route, settings and pack tests
    python3 pipeline.py run --graffitty <path> -- --editor   # any Godot command in the project

The scenes use res://worlds/bistro paths, so the Godot stages run in a
temporary overlay of a Graffitty checkout's Godot project, with this
repository at res://worlds/bistro/. The checkout itself is never changed: its
worlds/, .godot and project.godot stay as they are, so an open editor or
another run is unaffected. The overlay's Godot cache (this world's imports) is
kept in .build/godot/ between runs. --graffitty defaults to $GRAFFITTY_SOURCE.
The original archive is never modified.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent
ID = 'bistro'
# Where the packed preview's own script is linked in its overlay project.
SOURCE = f'{ID}-source'
# This repository's Godot cache (.godot of its overlays), kept between runs.
CACHE = ROOT / '.build/godot'


def main():
    argv = sys.argv[1:]
    extra = argv[argv.index('--') + 1:] if '--' in argv else []
    argv = argv[:argv.index('--')] if '--' in argv else argv
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('stage', choices=['extract', 'preprocess', 'bake', 'denoise', 'export', 'godot', 'all', 'pack', 'test', 'run'])
    p.add_argument('--preset', choices=['preview', 'production'], default='preview')
    p.add_argument('--blender', default=shutil.which('blender') or 'blender')
    p.add_argument('--godot', default=shutil.which('godot') or 'godot')
    p.add_argument('--graffitty', type=Path, default=os.environ.get('GRAFFITTY_SOURCE'),
        help='Graffitty checkout (default: $GRAFFITTY_SOURCE)')
    p.add_argument('--out', type=Path, default=ROOT / 'dist', help='Pack output directory (default: dist/)')
    p.add_argument('--limit', type=int, help='Diagnostic only: bake first N chunks; export refuses incomplete bakes')
    a = p.parse_args(argv)
    if a.limit is not None and a.limit < 1:
        p.error("--limit must be positive")
    if a.graffitty is None:
        p.error('pass --graffitty <Graffitty checkout> or set GRAFFITTY_SOURCE')
    project = (a.graffitty / 'frontends/godot/project').resolve()
    if not (project / 'project.godot').is_file():
        p.error(f'{a.graffitty} is not a Graffitty checkout (no frontends/godot/project/project.godot)')
    config = json.loads((ROOT / 'pipeline.json').read_text())
    build = ROOT / '.build' / a.preset
    build.mkdir(parents=True, exist_ok=True)
    (ROOT / '.build' / '.gdignore').touch()
    stages = ['extract', 'preprocess', 'bake', 'denoise', 'export', 'godot'] if a.stage == 'all' else [a.stage]
    checkout = project
    with overlay_project(checkout) as project:
        if not seeded_from_cache(project) and any(stage in ('godot', 'pack', 'test', 'run') for stage in stages):
            # No cache of this world's imports yet: import once.
            subprocess.run([a.godot, '--headless', '--path', str(project), '--editor', '--import'], check=True, cwd=project)
        for stage in stages:
            print(f'\n=== {stage} ({a.preset}) ===', flush=True)
            if stage == 'extract':
                archive = ROOT / config['archive']
                with archive.open('rb') as source:
                    digest = hashlib.file_digest(source, 'sha256').hexdigest()
                destination = ROOT / '.build' / 'source'
                destination.mkdir(exist_ok=True)
                with zipfile.ZipFile(archive) as z:
                    for member in z.infolist():
                        target = (destination / member.filename).resolve()
                        if not target.is_relative_to(destination.resolve()):
                            raise ValueError(f'Unsafe archive path: {member.filename}')
                        if member.is_dir():
                            target.mkdir(parents=True, exist_ok=True)
                        else:
                            crc = 0
                            if target.exists() and target.stat().st_size == member.file_size:
                                with target.open('rb') as existing:
                                    for block in iter(lambda: existing.read(1024*1024), b''):
                                        crc = zlib.crc32(block, crc)
                                if crc == member.CRC:
                                    continue
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with z.open(member) as source, target.open('wb') as out:
                                shutil.copyfileobj(source, out)
                (build / 'source.json').write_text(json.dumps({'archive': config['archive'], 'sha256': digest,
                    'sources': config['sources']}, indent=2) + '\n')
            elif stage == 'denoise':
                subprocess.run([a.blender, '--background', '--python-exit-code', '1', '--threads', '8',
                    '--python', str(ROOT/'tools/denoise_lightmaps.py'), '--', a.preset], check=True, cwd=ROOT)
            elif stage == 'pack':
                subprocess.run([a.godot, '--headless', '--path', str(project), '--script',
                    'res://worlds/bistro/tools/build_pack.gd', '--', str(a.out.resolve())], check=True, cwd=project)
                print(a.out.resolve() / 'bistro.pck')
            elif stage == 'godot':
                for tool in ['import_baked.gd', 'link_destinations.gd']:
                    subprocess.run([a.godot, '--headless', '--path', str(project), '--script',
                        f'res://worlds/bistro/tools/{tool}', '--', a.preset], check=True, cwd=project)
            elif stage == 'test':
                pack = a.out.resolve() / 'bistro.pck'
                if not pack.is_file():
                    raise SystemExit(f'{pack} is missing; run pipeline.py pack first')
                subprocess.run([sys.executable, '-m', 'unittest', 'tests/test_pipeline_overlay.py'], check=True, cwd=ROOT)
                for test in ['bistro_routes_smoke.gd', 'bistro_settings_smoke.gd']:
                    print(f'--- {test}', flush=True)
                    godot_test([a.godot, '--headless', '--path', str(project), '--script',
                        f'res://worlds/bistro/tests/{test}', '--'], project, test)
                # The packed preview must see only the pack at res://worlds/bistro/
                # (Graffitty refuses a pack a loose copy or its imports would
                # shadow), so it gets its own overlay without either.
                print('--- preview.gd', flush=True)
                with overlay_project(checkout, SOURCE) as overlay:
                    godot_test([a.godot, '--headless', '--path', str(overlay), '--script',
                        f'res://worlds/{SOURCE}/tests/preview.gd', '--', f'--world-pack={pack}', '--tabs=9',
                        '--shell=/bin/sh', '--no-focus-skip'], overlay, 'preview.gd')
            elif stage == 'run':
                subprocess.run([a.godot, '--path', str(project), *extra], check=True, cwd=project)
            else:
                args = [a.blender, '--background', '--python-exit-code', '1', '--threads', '8', '--python',
                    str(ROOT / 'tools' / 'blender_pipeline.py'), '--', stage, a.preset]
                if a.limit:
                    args += ['--limit', str(a.limit)]
                subprocess.run(args, check=True, cwd=ROOT)


def godot_test(command, project, name):
    """Run a test script in a private home with its own session server, so its
    tabs never open in the user's sessions. Godot exits 0 when the script fails
    to parse, so script errors fail too."""
    sys.path.insert(0, str(Path(project).parents[2] / 'tests/support'))
    from e2e_server import PrivateServer
    with tempfile.TemporaryDirectory(prefix='bistro-test-') as tmp:
        home = Path(tmp).resolve()
        env = {k: v for k, v in os.environ.items() if not k.startswith(('GRAFFITTY_', 'GFT_'))}
        for kind in ('CONFIG', 'STATE', 'CACHE', 'DATA'):
            env[f'XDG_{kind}_HOME'] = str(home / kind.lower())
        with PrivateServer(env, home, None):
            proc = subprocess.Popen(command, cwd=project, env=env, text=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, errors='replace')
            errors = 0
            for line in proc.stdout:
                print(line, end='', flush=True)
                errors += line.startswith('SCRIPT ERROR:')
            proc.wait()
    if proc.returncode != 0 or errors:
        raise SystemExit(f'{name} failed (exit {proc.returncode}, {errors} script errors)')


@contextlib.contextmanager
def overlay_project(project, name=ID):
    """A temporary Godot project: Graffitty's `project`, with only this
    repository in worlds/, linked as res://worlds/<name>/. It keeps the
    checkout's depth below a tests/ link, so test scripts' relative paths
    into Graffitty's tests/ resolve as in the checkout.

    Nothing Godot writes reaches the checkout: the project tree is copied
    (copy-on-write clones where the file system has them), symlinks
    resolved, so a new .uid or .import lands in the copy. Without clones
    (ext4, NTFS) that is a full copy of the project, a few hundred MB, per
    overlay. Only folders Godot
    never scans (holding .gdignore, such as dist/) are linked. .godot is its
    own copy:
    - `name` ID: of CACHE (else the checkout's .godot, for fast imports),
      saved back to CACHE after a successful run;
    - `name` SOURCE (the packed smoke): of the checkout's .godot without this
      world's imports, so only the pack provides them; never saved.
    user:// is the custom user directory of project.godot, outside both."""
    project = Path(project)
    with tempfile.TemporaryDirectory(prefix=f'{ID}-overlay-') as temporary:
        root = Path(temporary)
        overlay = root / 'frontends/godot/project'
        overlay.mkdir(parents=True)
        _link(project.parents[2] / 'tests', root / 'tests')  # Outside res://: Godot never writes there.
        for entry in project.iterdir():
            if entry.name in ('worlds', '.godot'):
                continue
            if entry.is_dir() and (entry / '.gdignore').exists():
                _link(entry.resolve(), overlay / entry.name)
            else:
                _clone(entry, overlay / entry.name)
        (overlay / 'worlds').mkdir()
        _link(ROOT, overlay / 'worlds' / name)
        seeded = name == ID and _seed_from_cache(overlay / '.godot')
        if not seeded and (project / '.godot').is_dir():
            _clone(project / '.godot', overlay / '.godot')
        # What this overlay's .godot actually came from, for seeded_from_cache().
        (overlay / '.godot').mkdir(exist_ok=True)
        (overlay / '.godot' / SEED).write_text('cache' if seeded else 'checkout')
        if name != ID:
            for imported in own_imports(overlay / '.godot/imported'):
                imported.unlink()
        try:
            yield overlay
            if name == ID and (overlay / '.godot').is_dir():
                _save_cache(overlay / '.godot')
        finally:
            if os.name == 'nt':
                # Remove junctions, never what they point to.
                for place in [root / 'tests', overlay / 'worlds' / name, *overlay.iterdir()]:
                    if _is_junction(place):
                        os.rmdir(place)


SEED = 'pipeline-seed.txt'


def seeded_from_cache(overlay):
    """Whether `overlay`'s .godot is a copy of this world's cache (else of the
    checkout's, and this world still needs importing). Read from the copy,
    so a concurrent save moving the cache aside cannot mislead it."""
    seed = Path(overlay) / '.godot' / SEED
    return seed.is_file() and seed.read_text() == 'cache'


def own_imports(imported):
    """Files in a .godot/imported folder that this repository's files at
    res://worlds/<ID>/ import to. Godot names them `<file>-<md5 of the
    res:// path>.<ext>`."""
    if not imported.is_dir():
        return []
    skip = {'.git', '.build', 'original', 'dist', 'release'}
    names = set()
    # Linked folders (a worktree's generated/meshes) hold world files too.
    for folder, folders, files in os.walk(ROOT, followlinks=True):
        folders[:] = [f for f in folders if not (Path(folder) == ROOT and f in skip)]
        for file in files:
            path = f'res://worlds/{ID}/' + (Path(folder) / file).relative_to(ROOT).as_posix()
            names.add((file, hashlib.md5(path.encode()).hexdigest()))
    pattern = re.compile(r'^(.*)-([0-9a-f]{32})\.')
    return [entry for entry in imported.iterdir()
            if (match := pattern.match(entry.name)) and (match[1], match[2]) in names]


def _link(target, place):
    if os.name == 'nt':
        # A junction needs no Developer Mode or administrator rights.
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(place), str(target)], check=True, stdout=subprocess.DEVNULL)
    else:
        place.symlink_to(target, target_is_directory=target.is_dir())


def _clone(source, destination):
    """Copy a file or folder, symlinks resolved, as copy-on-write clones
    where the file system allows."""
    if sys.platform == 'darwin':
        subprocess.run(['/bin/cp', '-c', '-R', '-L', str(source), str(destination)], check=True)
    elif sys.platform.startswith('linux'):
        subprocess.run(['cp', '-R', '-L', '--reflink=auto', str(source), str(destination)], check=True)
    elif Path(source).is_dir():
        shutil.copytree(source, destination, symlinks=False)
    else:
        shutil.copy2(source, destination)


def _is_junction(path):
    """A Windows directory junction (os.path.isjunction needs Python 3.12)."""
    if hasattr(os.path, 'isjunction'):
        return os.path.isjunction(path)
    try:
        status = os.lstat(path)
    except OSError:
        return False
    reparse_point, mount_point = 0x400, 0xA0000003  # FILE_ATTRIBUTE_REPARSE_POINT, IO_REPARSE_TAG_MOUNT_POINT
    return bool(getattr(status, 'st_file_attributes', 0) & reparse_point) and getattr(status, 'st_reparse_tag', 0) == mount_point


def _seed_from_cache(godot):
    """Clones CACHE to `godot`. False when there is none, or another run
    replaced it mid-copy (the caller then seeds from the checkout)."""
    if not CACHE.is_dir():
        return False
    try:
        _clone(CACHE, godot)
        return True
    except (OSError, subprocess.CalledProcessError):
        shutil.rmtree(godot, ignore_errors=True)
        return False


def _save_cache(godot):
    """Replace CACHE with `godot`. Runs may save at once: each moves its copy
    in by renames, retrying when another run's lands in between; the last
    one in wins. Replaced caches are removed once no run can still be
    copying them (after ten minutes)."""
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    staging = CACHE.with_name(f'godot.new.{os.getpid()}.{time.time_ns()}')
    shutil.move(str(godot), str(staging))
    for _ in range(20):
        try:
            CACHE.rename(CACHE.with_name(f'godot.old.{os.getpid()}.{time.time_ns()}'))
        except FileNotFoundError:
            pass
        except OSError:
            continue
        try:
            staging.rename(CACHE)
            break
        except OSError:
            continue  # Another run's cache landed first; move it aside again.
    else:
        shutil.rmtree(staging, ignore_errors=True)
    for old in CACHE.parent.glob('godot.old.*'):
        moved = old.name.rsplit('.', 1)[-1]  # When it was moved aside, in ns.
        if moved.isdigit() and time.time_ns() - int(moved) > 600 * 10**9:
            shutil.rmtree(old, ignore_errors=True)


if __name__ == '__main__':
    main()
