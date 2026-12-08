"""Check a staged Windows runtime or its ZIP. Pass --output to build a checked ZIP."""

import argparse
import os
import posixpath
import re
import stat
import tempfile
import tomllib
import zipfile
from importlib import metadata
from pathlib import Path, PurePosixPath


class LayoutError(ValueError):
    pass


ELECTRON = 'runtime/desktop/node_modules/electron/dist/electron.exe'


def runtime_alias(path):
    parts = path.casefold().split('/')
    if len(parts) < 3 or parts[0] != 'runtime':
        return None
    components = ('backend', 'characters', 'scripts')
    if parts[1] in components:
        return parts[1], parts[1]
    if len(parts) >= 4 and parts[1] == 'app' and parts[2] in components:
        return parts[2], '/'.join(parts[1:3])
    if len(parts) >= 4 and parts[1] == 'tools':
        if parts[2] == 'node' or re.fullmatch(r'node-v[\d.]+-win-(?:x64|arm64|x86)', parts[2]):
            return 'node', '/'.join(parts[1:3])
    if parts[1] == 'node':
        return 'node', 'node'
    if len(parts) >= 4 and parts[1:3] == ['app', 'node']:
        return 'node', 'app/node'
    return None


def check_files(paths):
    layouts = {}
    count = 0
    electron = False
    for name in paths:
        count += 1
        electron |= name.casefold() == ELECTRON
        match = runtime_alias(name)
        if match:
            component, location = match
            previous = layouts.setdefault(component, location)
            if location != previous:
                raise LayoutError(f'{component} appears in both runtime/{previous} and runtime/{location}')
    if 'backend' not in layouts or not (electron or 'node' in layouts):
        raise LayoutError('Expected a packaged runtime with a backend and Electron or bundled Node')
    return count


def is_link(meta):
    return stat.S_ISLNK(meta.st_mode) or bool(getattr(meta, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def entries(root):
    if is_link(root.lstat()):
        raise LayoutError(f'Linked package root: {root}')
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as children:
            for child in sorted(children, key=lambda item: item.name):
                path = Path(child.path)
                if is_link(child.stat(follow_symlinks=False)):
                    raise LayoutError(f'Linked file or directory: {path.relative_to(root)}')
                is_dir = child.is_dir(follow_symlinks=False)
                yield path, is_dir
                if is_dir:
                    pending.append(path)


def check_archive(path):
    with zipfile.ZipFile(path) as archive:
        root = None
        paths = []
        seen = set()
        for item in archive.infolist():
            name = PurePosixPath(item.filename.replace('\\', '/'))
            if not name.parts or name.is_absolute() or '..' in name.parts:
                raise LayoutError(f'Unexpected archive path: {name}')
            key = name.as_posix().casefold()
            if key in seen:
                raise LayoutError(f'Duplicate Windows path in ZIP: {name}')
            seen.add(key)
            if stat.S_ISLNK(item.external_attr >> 16) or item.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise LayoutError(f'Linked ZIP entry: {name}')
            root = root or name.parts[0]
            if name.parts[0] != root:
                raise LayoutError('Expected a single package directory in the ZIP')
            if not item.is_dir():
                paths.append('/'.join(name.parts[1:]))
        return check_files(paths)


def development_files(backend, files):
    """Remove only files owned exclusively by the installed development dependency graph."""
    project = backend / 'pyproject.toml'
    env = backend / '.venv'
    site = env / 'Lib/site-packages'
    if not project.is_file() or not site.is_dir():
        return set()
    config = tomllib.loads(project.read_text('utf-8'))
    dev = config.get('dependency-groups', {}).get('dev', [])
    if not dev:
        return set()
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    version = re.search(r'(?m)^version(?:_info)?\s*=\s*(\d+\.\d+\.\d+)', (env / 'pyvenv.cfg').read_text())
    if not version:
        raise LayoutError('Cannot determine the packaged Python version')
    target = default_environment() | dict(
        os_name='nt', sys_platform='win32', platform_system='Windows', platform_machine='AMD64',
        implementation_name='cpython', platform_python_implementation='CPython', implementation_version=version[1],
        python_version=version[1].rsplit('.', 1)[0], python_full_version=version[1],
    )
    installed = {canonicalize_name(d.metadata['Name']): d for d in metadata.distributions(path=[str(site)])}

    def closure(requirements, *, required):
        pending = [(Requirement(item), '') for item in requirements]
        visited = set()
        while pending:
            req, parent_extra = pending.pop()
            if req.marker and not req.marker.evaluate(target | {'extra': parent_extra}):
                continue
            name = canonicalize_name(req.name)
            dist = installed.get(name)
            if dist is None:
                if required:
                    raise LayoutError(f'Missing Windows runtime dependency: {req.name}')
                continue
            for extra in {''} | req.extras:
                if (name, extra) in visited:
                    continue
                visited.add((name, extra))
                pending.extend((Requirement(item), extra) for item in (dist.requires or []))
        return {name for name, _ in visited}

    production = closure(config['project']['dependencies'], required=True)
    only_dev = closure(dev, required=False) - production
    removed, retained = set(), set()
    for name, dist in installed.items():
        owned = removed if name in only_dev else retained
        if name in only_dev and dist.files is None:
            raise LayoutError(f'Cannot verify ownership of development package {name}')
        for entry in dist.files or ():
            path = Path(posixpath.normpath((site / entry).as_posix()))
            if path.is_relative_to(env):
                owned.add(path)
    removed -= retained
    # Don't leave empty namespace packages behind, or remove shared namespace directories.
    empty = {parent for path in removed for parent in path.parents if parent.is_relative_to(env)}
    for path, directory in files:
        if not directory and path.is_relative_to(env) and path not in removed:
            empty.difference_update(path.parents)
    return removed | empty


def distribution_files(source, files):
    """Publish the traced Next.js runtime, static files and fresh-install data layout."""
    web = source / 'runtime' / 'frontend'
    standalone = web / '.next' / 'standalone'
    traced = (standalone / 'server.js').is_file()
    if traced:
        build_id = standalone / '.next' / 'BUILD_ID'
        if not build_id.is_file() or not (standalone / 'node_modules').is_dir():
            raise LayoutError('Incomplete Next.js standalone build')
        if (web / '.next' / 'BUILD_ID').is_file() and build_id.read_bytes() != (web / '.next' / 'BUILD_ID').read_bytes():
            raise LayoutError('Next.js standalone and static build IDs differ')
    assets = [Path(p) for p in ('public', '.next/static') if (web / p).is_dir()]
    has_electron = (source / ELECTRON).is_file()
    backend = source / 'runtime/backend'
    if not backend.is_dir():
        backend = source / 'runtime/app/backend'
    development = development_files(backend, files)
    for path, is_dir in files:
        relative = path.relative_to(source)
        parts = relative.parts
        alias = runtime_alias(relative.as_posix() + ('/' if is_dir else ''))
        if path in development or (has_electron and alias and alias[0] == 'node'):
            continue
        if path.name in ('.env', '报错日志.txt') or '__pycache__' in parts or '.pytest_cache' in parts:
            continue
        if parts[:2] in (('runtime', 'logs'), ('runtime', 'logs-archive')):
            continue
        if 'backend' in parts and 'data' in parts and path.name.endswith(('.db', '.db-wal', '.db-shm', '.sqlite', '.sqlite3')):
            continue
        if traced and path.is_relative_to(web) and path != web:
            if path.is_relative_to(standalone):
                suffix = path.relative_to(standalone)
                if path == standalone or any(suffix.is_relative_to(asset) for asset in assets):
                    continue
                relative = web.relative_to(source) / suffix
            elif not any(path.is_relative_to(web / asset) for asset in assets):
                continue
        yield path, relative, is_dir


def check_or_pack(source, output):
    source = source.absolute()
    if source.is_file():
        if output:
            raise LayoutError('--output needs an unpacked runtime directory')
        return check_archive(source)
    files = list(entries(source))
    count = check_files(path.relative_to(source).as_posix() for path, is_dir in files if not is_dir)
    if not output:
        return count
    if output.resolve().is_relative_to(source.resolve()):
        raise LayoutError('Choose a ZIP destination outside the package directory')
    selected = list(distribution_files(source, files))
    count = check_files(relative.as_posix() for _, relative, is_dir in selected if not is_dir)
    # The previous ZIP is still usable if validation or compression fails.
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix='.zip', delete=False) as temp:
        temporary = Path(temp.name)
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path, relative, _ in selected:
                if is_link(path.lstat()):
                    raise LayoutError(f'Entry changed into a link during packing: {path}')
                archive.write(path, Path(source.name) / relative)
        if check_archive(temporary) != count:
            raise LayoutError('Written ZIP has a different file count')
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return count


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='directory containing runtime/, or the distributed ZIP')
    parser.add_argument('--output', type=Path, help='write the checked directory to this ZIP')
    args = parser.parse_args()
    try:
        total = check_or_pack(args.source, args.output)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'ERROR: {exc}\n')
    print(f'OK: {total} files in {args.output or args.source}')
