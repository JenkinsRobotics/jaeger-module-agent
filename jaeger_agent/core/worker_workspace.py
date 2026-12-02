"""Bounded worker artifacts. No host execution, credentials or shared writable files."""
import ast
import hashlib
import difflib
import json
from pathlib import Path
import shutil

from pydantic import BaseModel, Field
from jaeger_os.core.tools.tool_schema import ToolDef

MAX_FILE = 256_000
MAX_TOTAL = 4_000_000


def under(root, name):
    root = Path(root).resolve()
    path = Path(name)
    if not name or path.is_absolute() or any(p in {'.', '..'} or p.startswith('.') for p in path.parts):
        raise ValueError('Use a relative path without hidden or parent directories')
    target = root / path
    if any(p.is_symlink() for p in [target, *target.parents] if p.is_relative_to(root)):
        raise ValueError('Symbolic links are not supported in worker files')
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError('Path escapes the worker workspace')
    return target


class WorkerWorkspace:
    def __init__(self, root, ident):
        if not ident.isalnum():
            raise ValueError('Invalid worker ID')
        self.home = Path(root).resolve() / ident
        self.files = self.home / 'files'
        self.base = self.home / 'base'

    def seed(self, source, paths):
        if len(paths) > 40:
            raise ValueError('Choose at most 40 workspace source files')
        self.files.mkdir(parents=True, exist_ok=True)
        self.base.mkdir(parents=True, exist_ok=True)
        total = 0
        for name in paths:
            src = under(Path(source), name)
            if src.stat().st_size > MAX_FILE:
                raise ValueError('Source file is too large')
            content = src.read_text(encoding='utf-8')
            total += len(content.encode())
            if total > MAX_TOTAL:
                raise ValueError('Worker source exceeds 4 MB')
            for root in (self.files, self.base):
                target = under(root, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding='utf-8')

    def listing(self):
        return sorted(str(p.relative_to(self.files)) for p in self.files.rglob('*') if p.is_file())

    def read(self, path):
        target = under(self.files, path)
        if target.stat().st_size > MAX_FILE:
            raise ValueError('File exceeds the preview limit')
        return {'path': path, 'content': target.read_text(encoding='utf-8')}

    def write(self, path, content):
        target = under(self.files, path)
        data = content.encode('utf-8')
        files = self.listing()
        if len(data) > MAX_FILE or len(files) >= 40 and path not in files:
            raise ValueError('Worker limit: 40 files, 256 KB per file')
        total = sum(under(self.files, p).stat().st_size for p in files if p != path)
        if total + len(data) > MAX_TOTAL:
            raise ValueError('Worker output exceeds 4 MB')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {'ok': True, 'path': path, 'bytes': len(data)}

    def review(self):
        changes = []
        digest = hashlib.sha256()
        for name in self.listing():
            after = self.read(name)['content']
            digest.update(json.dumps([name, after], ensure_ascii=False).encode())
            previous = under(self.base, name)
            before = previous.read_text(encoding='utf-8') if previous.exists() else ''
            if previous.exists() and before == after:
                continue
            error = ''
            try:
                if name.endswith('.py'):
                    ast.parse(after)
                elif name.endswith('.json'):
                    json.loads(after)
            except (SyntaxError, ValueError) as exc:
                error = str(exc)
            changes.append({'path': name, 'kind': 'edited' if previous.exists() else 'created',
                            'validation': error or ('Syntax valid' if name.endswith(('.py', '.json')) else 'Not validated'),
                            'diff': ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        fromfile=name, tofile=name))[:40000]})
        return {'files': changes, 'review_token': digest.hexdigest(), 'published': (self.home / 'published.json').exists(),
                'boundary': 'Private file workspace; Python/JSON syntax checks do not execute code or verify behavior.'}

    def publish(self, destination, review_token):
        # Publish a separate deliverable after review. Never overwrite the
        # source project, and never apply hidden executable configuration.
        target = under(Path(destination), 'delegated/' + self.home.name)
        if target.exists() or (self.home / 'published.json').exists():
            raise ValueError('Worker output was already published')
        review = self.review()
        if not review_token or review_token != review['review_token']:
            raise ValueError('Files changed since review; inspect the current diffs first')
        if not review['files']:
            raise ValueError('No changes to publish')
        if any(f['validation'] not in {'Syntax valid', 'Not validated'} for f in review['files']):
            raise ValueError('Fix syntax errors before publishing')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.files, target, symlinks=False)
        (self.home / 'published.json').write_text(json.dumps({'path': str(target)}))
        return {'ok': True, 'path': str(target), 'note': 'Published separately; source files were not overwritten.'}

    def tools(self):
        class File(BaseModel):
            path: str = Field(min_length=1, max_length=300)
        class Write(File):
            content: str = Field(max_length=MAX_FILE)
        class Empty(BaseModel):
            pass
        def write(path, content):
            from jaeger_os.core.safety.permissions import current_policy, PermissionRequest, PermissionTier
            current_policy().check(PermissionRequest(PermissionTier.WRITE_LOCAL, 'worker', 'write', path))
            return self.write(path, content)
        return [ToolDef('worker_list_files', 'List your private workspace files.', Empty,
                        lambda: {'files': self.listing()}, side_effect='read'),
                ToolDef('worker_read_file', 'Read a private workspace file.', File, self.read, side_effect='read'),
                ToolDef('worker_write_file', 'Create or replace a private file for parent review.', Write, write, side_effect='write'),
                ToolDef('worker_check_files', 'Check Python/JSON syntax and review file changes. Does not run tests.', Empty,
                        self.review, side_effect='read')]


class WorkerWritesOnly:
    """Authority is limited to the private file tool, after parent admission."""
    def confirm(self, request):
        from jaeger_os.core.safety.permissions import PermissionTier
        return request.tier == PermissionTier.WRITE_LOCAL and request.skill == 'worker' and request.operation == 'write'
