"""受限归档提取器的子进程入口。"""

import shutil
import sys
import tarfile
from pathlib import Path, PurePosixPath

MIB = 1024 * 1024


def extract_file(archive, member, destination):
    found = False
    total = 0
    with tarfile.open(archive, "r|gz") as tar:
        for index, entry in enumerate(tar):
            path = PurePosixPath(entry.name)
            total += entry.size
            if (
                path.is_absolute()
                or ".." in path.parts
                or not (entry.isfile() or entry.isdir())
                or total > 600 * MIB
                or index > 256
            ):
                raise ValueError
            if str(path) == member:
                if found or not entry.isfile():
                    raise ValueError
                with tar.extractfile(entry) as src, destination.open("xb") as dst:
                    shutil.copyfileobj(src, dst, length=MIB)
                found = True
    if not found:
        raise ValueError


if __name__ == "__main__":
    extract_file(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
