"""pipeline.py's overlay project never writes into the Graffitty checkout.

    python3 -m unittest tests/test_pipeline_overlay.py
"""
import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('pipeline', Path(__file__).resolve().parents[1] / 'pipeline.py')
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): (p.read_bytes() if p.is_file() and not p.is_symlink() else None)
            for p in sorted(folder.rglob('*'))}


class OverlayTests(unittest.TestCase):
    def test_the_checkout_is_untouched_and_the_world_keeps_its_own_cache(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            checkout = root / 'graffitty/frontends/godot/project'
            (checkout / 'scenes').mkdir(parents=True)
            (checkout / 'scenes/Host.gd').write_text('extends Node\n')
            (checkout / 'project.godot').write_text('config_version=5\n')
            (checkout / 'worlds/other-world').mkdir(parents=True)
            (root / 'graffitty/tests').mkdir()
            imported = checkout / '.godot/imported'
            imported.mkdir(parents=True)
            host = imported / f'icon.png-{hashlib.md5(b"res://icon.png").hexdigest()}.ctex'
            host.write_text('host')
            world_path = f'res://worlds/{pipeline.ID}/pipeline.py'
            stale = imported / f'pipeline.py-{hashlib.md5(world_path.encode()).hexdigest()}.ctex'
            stale.write_text('an old import of this world')
            before = snapshot(checkout)
            pipeline.CACHE = root / 'cache/godot'

            with pipeline.overlay_project(checkout) as overlay:
                self.assertEqual([p.name for p in (overlay / 'worlds').iterdir()], [pipeline.ID])
                self.assertEqual((overlay / 'worlds' / pipeline.ID).resolve(), pipeline.ROOT)
                self.assertFalse((overlay / '.godot').is_symlink())
                self.assertFalse((overlay / 'project.godot').is_symlink())
                (overlay / '.godot/imported/new-import.ctex').write_text('world import')
                (overlay / '.godot/global_script_class_cache.cfg').write_text('classes')
                (overlay / 'project.godot').write_text('changed by an editor\n')
            self.assertEqual(snapshot(checkout), before, 'The checkout is unchanged')
            self.assertTrue((pipeline.CACHE / 'imported/new-import.ctex').is_file(), 'The world keeps its imports')

            with pipeline.overlay_project(checkout) as overlay:
                self.assertTrue((overlay / '.godot/imported/new-import.ctex').is_file(), 'The next run starts from the cache')

            with pipeline.overlay_project(checkout, pipeline.SOURCE) as overlay:
                self.assertEqual([p.name for p in (overlay / 'worlds').iterdir()], [pipeline.SOURCE])
                self.assertTrue((overlay / '.godot/imported' / host.name).is_file(), 'Host imports stay')
                self.assertFalse((overlay / '.godot/imported' / stale.name).exists(), "Only the pack provides the world's imports")
                self.assertFalse((overlay / '.godot/imported/new-import.ctex').exists(), 'Not seeded from the cache')
                (overlay / '.godot/imported/packed-run.ctex').write_text('x')
            self.assertEqual(snapshot(checkout), before, 'The checkout is unchanged')
            self.assertFalse((pipeline.CACHE / 'imported/packed-run.ctex').exists(), 'The packed run is not cached')


if __name__ == '__main__':
    unittest.main()
