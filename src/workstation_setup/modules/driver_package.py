"""Чтение метаданных INF средствами Windows без регистрации пакета."""
import ctypes
from ctypes import wintypes
from pathlib import Path

from ..core.config import SetupError
from ..core.paths import inside


def check_catalog(inf: Path) -> None:
    api = ctypes.WinDLL("setupapi", use_last_error=True)
    api.SetupOpenInfFileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.UINT)]
    api.SetupOpenInfFileW.restype = wintypes.HANDLE
    api.SetupCloseInfFile.argtypes = [wintypes.HANDLE]
    api.SetupGetLineTextW.argtypes = [ctypes.c_void_p, wintypes.HANDLE, wintypes.LPCWSTR,
                                      wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                                      ctypes.POINTER(wintypes.DWORD)]
    error_line = wintypes.UINT()
    handle = api.SetupOpenInfFileW(str(inf), None, 2, ctypes.byref(error_line))  # INF_STYLE_WIN4
    if handle == wintypes.HANDLE(-1).value:
        raise SetupError(f"Windows не прочла INF {inf}, строка {error_line.value}, код {ctypes.get_last_error()}")
    try:
        for key in ("CatalogFile.ntamd64", "CatalogFile.nt", "CatalogFile"):
            filename = ctypes.create_unicode_buffer(4096)
            if api.SetupGetLineTextW(None, handle, "Version", key, filename, len(filename), None):
                catalog = inside(inf.parent, filename.value)
                if not catalog.is_file():
                    raise SetupError(f"В комплекте драйвера отсутствует каталог подписи: {catalog}")
                break
            # ERROR_LINE_NOT_FOUND: Windows допускает системные INF без CatalogFile.
            if ctypes.get_last_error() & 0xFFFFFFFF != 0xE0000102:
                raise SetupError(f"Ошибка чтения {key} в {inf}: код {ctypes.get_last_error()}")
    finally:
        api.SetupCloseInfFile(handle)
