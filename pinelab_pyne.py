"""Source CLI adapter for private Windows CSV conversions.

The pinned engine's Windows publication primitive can produce malformed
destination names. Inside each unique per-run directory, use os.replace;
mapped writer promotions fall back to native POSIX rename with a terminated
UTF-16 name buffer. The installed package and other paths stay intact.

Native fallback adapted from PyneSys PyneCore's core/_file_io.py at commit
45bc81038422fe093457e5dca6d83c9883254b46 (Apache-2.0). Changes: scoped private
directory use and a NUL-terminated name buffer. Upstream source:
https://github.com/PyneSys/pynecore/blob/45bc81038422fe093457e5dca6d83c9883254b46/pynecore/core/_file_io.py
See third_party/licenses/pynecore-LICENSE.txt.
"""
import os
from pathlib import Path
import sys


def main():
    args = sys.argv[1:]
    if len(args) < 2 or args[0] != "--private-conversion-dir":
        raise SystemExit("Pine Lab's engine adapter requires a private conversion directory")
    private_dir = Path(args[1]).resolve(strict=True)
    if not private_dir.is_dir():
        raise SystemExit("private conversion directory does not exist")
    if os.name == "nt":
        import ctypes
        from pynecore.core import data_converter, ohlcv, _file_io as fio
        original_replace = data_converter.replace_file

        def replace_mapped_private_file(source, destination):


            handle = fio._kernel32.CreateFileW(str(source), fio._DELETE | fio._SYNCHRONIZE,
                fio._FILE_SHARE_READ | fio._FILE_SHARE_WRITE | fio._FILE_SHARE_DELETE,
                None, fio._OPEN_EXISTING, fio._FILE_ATTRIBUTE_NORMAL, None)
            if handle == fio._INVALID_HANDLE_VALUE:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                name = os.path.abspath(str(destination)).encode("utf-16-le")
                offset = fio._FileRenameInfo.file_name.offset
                buffer = ctypes.create_string_buffer(offset + len(name) + 2)
                info = ctypes.cast(buffer, ctypes.POINTER(fio._FileRenameInfo)).contents
                info.flags = fio._FILE_RENAME_REPLACE_IF_EXISTS | fio._FILE_RENAME_POSIX_SEMANTICS
                info.root_directory = None
                info.file_name_length = len(name)
                ctypes.memmove(ctypes.addressof(buffer) + offset, name, len(name))
                if not fio._kernel32.SetFileInformationByHandle(handle, fio._FILE_RENAME_INFO_EX,
                                                              buffer, len(buffer)):
                    raise ctypes.WinError(ctypes.get_last_error())
            finally:
                fio._kernel32.CloseHandle(handle)

        def private_replace(source, destination):
            if (Path(source).resolve().parent == private_dir
                    and Path(destination).resolve().parent == private_dir):
                try:
                    return os.replace(source, destination)
                except PermissionError:
                    return replace_mapped_private_file(source, destination)
            return original_replace(source, destination)

        data_converter.replace_file = private_replace


        ohlcv.replace_file = private_replace
        print("Pine Lab: Windows private publication compatibility v2 enabled.", file=sys.stderr)
    from pynecore.cli import app
    app(args=args[2:], prog_name="pyne")


if __name__ == "__main__":
    main()
