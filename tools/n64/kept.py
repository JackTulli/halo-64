"""What the converters' long steps made, kept by what they made it from.

A map's six sets of models (convert.py) take the same steps many times over:
the same shader's stages, the same triangles' colours, the same first-person
model prepared. And a cartridge's maps have the same weapons. A step that only
depends on its inputs goes through kept(step, inputs, make): the first time
make() is called; after that the result is read back.

- The key is a hash of the inputs' contents, all of them, of the step's name and
  of the program itself (program). Another input or another program is another
  key, so an old result is never given for a new input.
- Results are kept in this process, and in a folder where use() names one
  (convert.py --kept): the ROM builder's, in the folder of the build, which is
  deleted with it. Several conversions share it at once.
- A file in the folder has its contents' hash at its start. One that is cut off,
  damaged or empty is no result: the step is made again. A file appears whole
  (written beside its place, then moved there). A folder that cannot be written
  keeps nothing, and the conversion goes on.

Inputs and results are plain values (numbers, text, bytes, None, tuples, lists,
dicts): marshal's oldest form with binary numbers writes the same values as the
same bytes, to the last bit of a float. (No sets: their order is chance.) A
result is read back from its bytes each time, the first time too, so nobody can
change what is kept.
"""

import functools
import hashlib
import marshal
import os
import sys
import threading
from pathlib import Path

from .toolpaths import replace_shared

FORMAT = 2


@functools.lru_cache
def program():
    """the hash of this program: the packaged builder's file, which has all its
    modules in it, or all modules in this one's folder; and Python's and Pillow's versions"""
    import PIL
    made = hashlib.sha256(repr((sys.version, PIL.__version__)).encode())
    files = [Path(sys.executable)] if getattr(sys, "frozen", False) else sorted(Path(__file__).parent.rglob("*.py"))
    for path in files:
        made.update(path.name.encode() + hashlib.sha256(path.read_bytes()).digest())
    return made.digest()


def digest(*inputs):
    """the hash of plain values, all of their contents"""
    return hashlib.sha256(marshal.dumps(inputs, FORMAT)).digest()


class Kept:
    def __init__(self):
        self.folder = None
        self.made = {}

    def use(self, folder):
        """keeps the results in this folder too (None: in this process alone).
        Called as the program starts: its hash is of the files it was read from"""
        program()
        self.folder = Path(folder) if folder else None

    def __call__(self, step, inputs, make):
        """make()'s result, a plain value, which only depends on the inputs"""
        key = digest(program(), step, inputs).hex()
        data = self.made.get(key)
        if data is None and self.folder is not None:
            data = self.read(self.folder / key)
        if data is None:
            data = marshal.dumps(make(), FORMAT)
            if self.folder is not None:
                self.write(self.folder / key, data)
        self.made[key] = data
        return marshal.loads(data)

    @staticmethod
    def read(path):
        """a file's result, or None if it is not there or not whole"""
        try:
            contents = path.read_bytes()
        except OSError:
            return None
        return contents[32:] if hashlib.sha256(contents[32:]).digest() == contents[:32] else None

    @staticmethod
    def write(path, data):
        """(no result is worth the conversion: a disk that is full, or a file
        that Windows holds, leaves this one out)"""
        part = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.part")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(hashlib.sha256(data).digest() + data)
            replace_shared(part, path)
        except OSError:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                pass


kept = Kept()
