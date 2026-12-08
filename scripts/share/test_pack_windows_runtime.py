import tempfile
import unittest
import zipfile
from pathlib import Path

from pack_windows_runtime import LayoutError, check_or_pack


class WindowsReleaseTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name) / 'Eidolon-SC-local'
        self.output = self.root.with_suffix('.zip')
        self.put('runtime/backend/src/eidolon.py')
        self.put('runtime/tools/node/node.exe')

    def put(self, name, data=b'test'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_materialized_backend_fails_before_replacing_an_archive(self):
        check_or_pack(self.root, self.output)
        previous = self.output.read_bytes()
        self.put('runtime/app/backend/src/eidolon.py')
        with self.assertRaisesRegex(LayoutError, 'backend appears in both'):
            check_or_pack(self.root, self.output)
        self.assertEqual(self.output.read_bytes(), previous)

    def test_directory_junction_and_symlink_zip_flags(self):
        for attributes in (0x410, 0o120777 << 16):
            with self.subTest(attributes=attributes):
                with zipfile.ZipFile(self.output, 'w') as archive:
                    entry = zipfile.ZipInfo('Eidolon-SC-local/runtime/app/backend')
                    entry.external_attr = attributes
                    archive.writestr(entry, '../backend')
                with self.assertRaisesRegex(LayoutError, 'Linked ZIP entry'):
                    check_or_pack(self.output, None)

    def test_expanded_node_alias_in_a_zip(self):
        for alias in ('tools/node-v22.1.0-win-x64', 'node', 'app/node'):
            with self.subTest(alias=alias):
                check_or_pack(self.root, self.output)
                with zipfile.ZipFile(self.output, 'a') as archive:
                    archive.writestr(f'Eidolon-SC-local/runtime/{alias}/node.exe', b'test')
                with self.assertRaisesRegex(LayoutError, 'node appears in both'):
                    check_or_pack(self.output, None)

    def test_zip_paths_are_unique_on_windows(self):
        check_or_pack(self.root, self.output)
        with zipfile.ZipFile(self.output, 'a') as archive:
            archive.writestr('Eidolon-SC-local/runtime/tools/node/NODE.EXE', b'test')
        with self.assertRaisesRegex(LayoutError, 'Duplicate Windows path'):
            check_or_pack(self.output, None)

    def test_electron_build_keeps_shared_dependencies_and_checks_links_before_pruning(self):
        self.put('runtime/desktop/node_modules/electron/dist/electron.exe')
        self.put('runtime/backend/pyproject.toml', b'[project]\ndependencies=["play[voice]"]\n'
                 b'[dependency-groups]\ndev=["devtool"]\n')
        env = 'runtime/backend/.venv/'
        self.put(env + 'pyvenv.cfg', b'version_info = 3.11.9\n')
        site = env + 'Lib/site-packages/'
        def dist(name, requires):
            metadata = f'{name}-1.dist-info/'
            self.put(site + name + '/__init__.py')
            self.put(site + metadata + 'METADATA', ('Metadata-Version: 2.1\nName: ' + name +
                     '\nVersion: 1\n' + ''.join('Requires-Dist: ' + r + '\n' for r in requires)).encode())
            self.put(site + metadata + 'RECORD', ('\n'.join(p + ',,' for p in
                     (name + '/__init__.py', metadata + 'METADATA', metadata + 'RECORD'))).encode())
        dist('play', ['shared; extra == "voice" and sys_platform == "win32"'])
        dist('devtool', ['shared'])
        dist('shared', [])
        check_or_pack(self.root, self.output)
        with zipfile.ZipFile(self.output) as z:
            names = z.namelist()
            self.assertTrue(any('shared/__init__.py' in p for p in names))
            self.assertFalse(any('devtool' in p or 'tools/node' in p for p in names))
        self.put('runtime/app/node/node.exe')
        with self.assertRaisesRegex(LayoutError, 'node appears in both'):
            check_or_pack(self.root, self.output)

    def test_standalone_assets_and_clean_install(self):
        front = 'runtime/frontend/'
        for name in ['server.js', '.next/BUILD_ID', 'node_modules/next/index.js']:
            self.put(front + '.next/standalone/' + name)
        self.put(front + '.next/BUILD_ID')
        self.put(front + '.next/static/app.js')
        self.put(front + 'public/头像.png')
        self.put(front + 'node_modules/typescript/index.js')
        self.put('runtime/.env')
        self.put('runtime/backend/data/eidolon.db-wal')
        self.put('启动游戏.bat')
        self.assertEqual(check_or_pack(self.root, self.output), 8)
        with zipfile.ZipFile(self.output) as archive:
            files = {str(Path(p.filename).relative_to(self.root.name).as_posix()) for p in archive.infolist() if not p.is_dir()}
        self.assertEqual(files, {'启动游戏.bat', 'runtime/backend/src/eidolon.py', 'runtime/tools/node/node.exe',
                                 front + 'server.js', front + '.next/BUILD_ID', front + 'node_modules/next/index.js',
                                 front + '.next/static/app.js', front + 'public/头像.png'})
