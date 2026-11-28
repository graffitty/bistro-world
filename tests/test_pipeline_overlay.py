"""pipeline.py's overlay project never writes into the Graffitty checkout,
even under a real Godot import.

    python3 -m unittest tests/test_pipeline_overlay.py
"""
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest

spec = importlib.util.spec_from_file_location('pipeline', Path(__file__).resolve().parents[1] / 'pipeline.py')
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)
GODOT = os.environ.get('GODOT') or shutil.which('godot')
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/></svg>\n'


def snapshot(folder):
    """Every path below `folder` (symlinks not followed) and file contents."""
    result = {}
    for directory, folders, files in os.walk(folder):
        for name in folders + files:
            path = Path(directory) / name
            result[path.relative_to(folder).as_posix()] = None if path.is_dir() or path.is_symlink() else path.read_bytes()
    return result


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        graffitty = root / 'graffitty'
        self.checkout = graffitty / 'frontends/godot/project'
        (self.checkout / 'scenes').mkdir(parents=True)
        (self.checkout / 'project.godot').write_text('config_version=5\n\n[application]\n\nconfig/name="overlay-test"\n')
        (self.checkout / 'scenes/Fresh.gd').write_text('extends Node\n')  # No .uid yet: an import writes one.
        (self.checkout / 'scenes/fresh.svg').write_text(SVG)  # No .import yet.
        (graffitty / 'assets').mkdir()
        (graffitty / 'assets/icon.svg').write_text(SVG)
        (self.checkout / 'assets').symlink_to('../../../assets', target_is_directory=True)
        (self.checkout / 'dist').mkdir()
        (self.checkout / 'dist/.gdignore').touch()
        (self.checkout / 'worlds/other-world').mkdir(parents=True)
        (graffitty / 'tests').mkdir()
        imported = self.checkout / '.godot/imported'
        imported.mkdir(parents=True)
        (imported / f'host.svg-{hashlib.md5(b"res://host.svg").hexdigest()}.ctex').write_text('host')
        # A small stand-in for this repository.
        self.world = root / 'world'
        self.world.mkdir()
        (self.world / 'World.gd').write_text('extends Node\n')
        # A linked folder, as a worktree links generated/meshes (t23).
        (root / 'shared-meshes').mkdir()
        (root / 'shared-meshes/mesh.svg').write_text(SVG)
        (self.world / 'meshes').symlink_to(root / 'shared-meshes', target_is_directory=True)
        pipeline.ROOT = self.world
        pipeline.CACHE = self.world / '.build/godot'
        self.stale = imported / f'mesh.svg-{hashlib.md5(f"res://worlds/{pipeline.ID}/meshes/mesh.svg".encode()).hexdigest()}.ctex'
        self.stale.write_text('an old import of this world')
        self.graffitty = graffitty
        self.before = snapshot(graffitty)

    def tearDown(self):
        self.temporary.cleanup()

    def assert_checkout_unchanged(self):
        after = snapshot(self.graffitty)
        self.assertEqual(sorted(set(after) - set(self.before)), [], 'Nothing new in the checkout')
        self.assertEqual(after, self.before, 'The checkout is unchanged')

    @unittest.skipUnless(GODOT, 'needs godot on PATH (or GODOT)')
    def test_a_real_import_writes_only_into_the_overlay_and_the_cache(self):
        with pipeline.overlay_project(self.checkout) as overlay:
            self.assertEqual([p.name for p in (overlay / 'worlds').iterdir()], [pipeline.ID])
            self.assertFalse((overlay / 'scenes').is_symlink() or (overlay / 'project.godot').is_symlink())
            self.assertFalse((overlay / 'assets').is_symlink(), 'Linked assets are copied too')
            self.assertTrue((overlay / 'dist').is_symlink(), 'A folder Godot ignores may stay linked')
            subprocess.run([GODOT, '--headless', '--path', str(overlay), '--editor', '--import'], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            self.assertTrue((overlay / 'scenes/Fresh.gd.uid').is_file(), 'The import wrote a .uid (into the copy)')
            self.assertTrue((overlay / 'scenes/fresh.svg.import').is_file(), 'and an .import')
        self.assert_checkout_unchanged()
        self.assertTrue(any(p.name.startswith('mesh.svg-') for p in (pipeline.CACHE / 'imported').iterdir()), "The world's imports are cached")
        with pipeline.overlay_project(self.checkout, pipeline.SOURCE) as overlay:
            names = {p.name for p in (overlay / '.godot/imported').iterdir()}
            self.assertNotIn(self.stale.name, names, "Only the pack provides the world's imports, even from a linked folder")
            self.assertTrue(any(n.startswith('host.svg-') for n in names), 'Host imports stay')
        self.assert_checkout_unchanged()

    def test_concurrent_cache_saves_all_succeed(self):
        errors = []

        def save(index):
            try:
                for round in range(10):
                    godot = self.world / f'run-{index}-{round}'
                    (godot / 'imported').mkdir(parents=True)
                    (godot / 'imported' / f'from-{index}').write_text('x')
                    pipeline._save_cache(godot)
            except Exception as error:  # noqa: BLE001 - any failure is the finding
                errors.append(error)

        threads = [threading.Thread(target=save, args=(i,)) for i in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(list((pipeline.CACHE / 'imported').iterdir())), 1, "One run's whole cache, not a mix")


if __name__ == '__main__':
    unittest.main()
