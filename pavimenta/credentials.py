"""Optional per-user Windows encryption; no key is stored in a project or ZIP."""
import base64
import os


def _dpapi(value, decrypt=False):
    if os.name != "nt":
        raise ValueError("Recordar la clave solo está disponible con protección de Windows. Puedes usarla durante esta sesión.")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(value)
    source = Blob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    result = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        method = crypt.CryptUnprotectData
        method.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = method(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result))
    else:
        method = crypt.CryptProtectData
        method.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                           ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = method(ctypes.byref(source), "PAVIMENTA API", None, None, None, 1, ctypes.byref(result))
    if not ok:
        raise ValueError("Windows no ha podido proteger o recuperar la clave. Vuelve a introducirla.")
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel.LocalFree(ctypes.cast(result.data, ctypes.c_void_p))


def protect_key(key):
    return base64.b64encode(_dpapi(key.encode("utf-8"))).decode("ascii")


def unprotect_key(encoded):
    try:
        return _dpapi(base64.b64decode(encoded, validate=True), decrypt=True).decode("utf-8")
    except Exception:
        raise ValueError("No se pudo recuperar la clave protegida. Introdúcela de nuevo en Configurar IA.") from None
