"""Run-local, content-verified physical render assets. No review state lives here."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image

from workflow_timing import annotate, environment


VERSION = 1
KINDS = ('edge', 'core', 'shadow', 'piece', 'ungraded')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _encoded(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def pixels(image):
    """Hash working pixels with interpretation, not paths, object IDs or mtimes."""
    array = np.ascontiguousarray(image)
    digest = hashlib.sha256(_encoded((array.shape, str(array.dtype))))
    digest.update(memoryview(array).cast('B'))
    return digest.hexdigest()


def _engine():
    import paper_edges
    folder = Path(__file__).parent
    files = [folder/name for name in ('assembly_core.py', 'programmatic_render.py',
                                      'coupled_edges.py', 'paper_edges.py', 'render_cache.py')]
    files.append(paper_edges.PROFILE)
    return _sha(_encoded((VERSION, environment(), [_sha(path.read_bytes()) for path in files])))


def _atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


class Products:
    """Encode once per asset. A delivery always owns its bytes, even on a hit."""
    def __init__(self, images, record, encoded=None):
        self.images = images
        self.record = record
        self.encoded = encoded or {}

    def png(self, name):
        if name not in self.encoded:
            stream = io.BytesIO()
            self.images[name].save(stream, format='PNG')
            self.encoded[name] = stream.getvalue()
        return self.encoded[name]

    def image(self, name):
        if name not in self.images:
            with Image.open(io.BytesIO(self.encoded[name])) as im:
                self.images[name] = im.copy()
        return self.images[name]

    def export(self, name, path):
        path.write_bytes(self.png(name))


class RenderCache:
    """One instance per operation, shared storage only under the current run."""
    def __init__(self, root):
        self.home = Path(root)/'.render-cache' if root is not None else None
        self.engine = _engine() if self.home else None
        self.stats = {kind+suffix:0 for kind in KINDS for suffix in ('_hits','_misses')}
        self.stats['render_cache_errors'] = 0

    def _read(self, path, key, names):
        manifest = json.loads(path.read_bytes())
        body = manifest['body']
        if (manifest['sha256'] != _sha(_encoded(body)) or body['key'] != key
                or set(body['png']) != set(names) or not isinstance(body['record'],dict)):
            raise ValueError('render metadata changed')
        blobs = {}
        for name, digest in body['png'].items():
            if len(digest) != 64 or not all(c in '0123456789abcdef' for c in digest):
                raise ValueError('invalid render asset digest')
            data = (self.home/'png'/digest[:2]/(digest+'.png')).read_bytes()
            if _sha(data) != digest:
                raise ValueError('cached render pixels changed')
            blobs[name] = data
        return Products({}, body['record'], blobs)

    def _write(self, path, key, names, items):
        png = {}
        for name in names:
            data = items.png(name)
            digest = png[name] = _sha(data)
            blob = self.home/'png'/digest[:2]/(digest+'.png')
            if not blob.is_file() or _sha(blob.read_bytes()) != digest:
                _atomic(blob, data)
        # Publish only complete products, including the actual edge execution record.
        body = dict(key=key, record=items.record, png=png)
        _atomic(path, _encoded(dict(body=body, sha256=_sha(_encoded(body)))))

    def obtain(self, kind, inputs, names, render):
        if self.home:
            key = _sha(_encoded((self.engine,kind,inputs)))
            path = self.home/kind/key[:2]/(key+'.json')
            try:
                items = self._read(path, key, names)
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, KeyError):
                self.stats['render_cache_errors'] += 1
            else:
                self.stats[kind+'_hits'] += 1
                return items
        self.stats[kind+'_misses'] += 1
        # Source, approval and rendering errors must never be caught as cache misses.
        items = Products(*render())
        if self.home:
            try:
                self._write(path, key, names, items)
            except OSError:
                self.stats['render_cache_errors'] += 1
        return items

    def report(self):
        annotate(**self.stats)
        return self.stats.copy()
