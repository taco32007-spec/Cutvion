"""Use current disk capacity, leaving room for rendering and system files."""
import shutil

RESERVE = 2 * 1024**3


class OutOfSpace(Exception):
    pass


def available(folder):
    return max(0, shutil.disk_usage(folder).free - RESERVE)


def require(folder, size):
    if size > available(folder):
        raise OutOfSpace


def write(folder, output, data):
    require(folder, len(data))
    output.write(data)
