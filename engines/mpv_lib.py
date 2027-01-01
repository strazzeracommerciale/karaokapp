"""libmpv nello stesso processo: su macOS --wid incorpora solo così.

Un mpv avviato come processo separato non può disegnare nella NSView di Qt.
Il binario del pacchetto esporta l'API libmpv: si carica dopo aver reso
visibili le dylib accanto a mpv.app.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_MPV_FORMAT_STRING = 1
_MPV_FORMAT_FLAG = 3
_MPV_FORMAT_INT64 = 4
_MPV_FORMAT_DOUBLE = 5
_MPV_FORMAT_NODE = 6
_MPV_FORMAT_NODE_ARRAY = 7
_MPV_FORMAT_NODE_MAP = 8

_MPV_EVENT_NONE = 0
_MPV_EVENT_SHUTDOWN = 1
_MPV_EVENT_LOG_MESSAGE = 2
_MPV_EVENT_PROPERTY_CHANGE = 22

_MPV_RENDER_PARAM_INVALID = 0
_MPV_RENDER_PARAM_API_TYPE = 1
_MPV_RENDER_PARAM_OPENGL_INIT_PARAMS = 2
_MPV_RENDER_PARAM_OPENGL_FBO = 3
_MPV_RENDER_PARAM_FLIP_Y = 4
_MPV_RENDER_API_TYPE_OPENGL = b"opengl"

_REEXEC_FLAG = "KAROK_MPV_DYLD"

_GetProcAddress = ctypes.CFUNCTYPE(
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p
)
_RenderUpdateFn = ctypes.CFUNCTYPE(None, ctypes.c_void_p)


class _MpvRenderParam(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("data", ctypes.c_void_p),
    ]


class _MpvOpenGLInitParams(ctypes.Structure):
    _fields_ = [
        ("get_proc_address", _GetProcAddress),
        ("get_proc_address_ctx", ctypes.c_void_p),
    ]


class _MpvOpenGLFbo(ctypes.Structure):
    _fields_ = [
        ("fbo", ctypes.c_int),
        ("w", ctypes.c_int),
        ("h", ctypes.c_int),
        ("internal_format", ctypes.c_int),
    ]


class _MpvEvent(ctypes.Structure):
    _fields_ = [
        ("event_id", ctypes.c_int),
        ("error", ctypes.c_int),
        ("reply_userdata", ctypes.c_uint64),
        ("data", ctypes.c_void_p),
    ]


class _MpvEventProperty(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("format", ctypes.c_int),
        ("data", ctypes.c_void_p),
    ]


class _MpvNode(ctypes.Structure):
    """Nodo libmpv: serve a passare elenchi, per esempio audio-files."""


class _MpvNodeList(ctypes.Structure):
    _fields_ = [
        ("num", ctypes.c_int),
        ("values", ctypes.POINTER(_MpvNode)),
        ("keys", ctypes.POINTER(ctypes.c_char_p)),
    ]


class _MpvByteArray(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
    ]


class _MpvNodeUnion(ctypes.Union):
    _fields_ = [
        ("string", ctypes.c_char_p),
        ("flag", ctypes.c_int),
        ("int64", ctypes.c_int64),
        ("double_", ctypes.c_double),
        ("list", ctypes.POINTER(_MpvNodeList)),
        ("ba", ctypes.POINTER(_MpvByteArray)),
    ]


_MpvNode._fields_ = [
    ("u", _MpvNodeUnion),
    ("format", ctypes.c_int),
]


def mpv_bundle_paths() -> tuple[Path, Path, Path] | None:
    """Binario mpv, cartella lib e ICD MoltenVK, se il pacchetto Mac c'è."""
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "mpv.app")
    here = Path(__file__).resolve().parents[1]
    candidates.extend(
        (
            here / "mpv.app",
            Path("/Applications/KaraokeManager.app/Contents/MacOS/mpv.app"),
        )
    )
    for bundle in candidates:
        binary = bundle / "Contents" / "MacOS" / "mpv"
        libdir = bundle / "Contents" / "MacOS" / "lib"
        icd = bundle / "Contents" / "Resources" / "vulkan" / "icd.d" / "MoltenVK_icd.json"
        if binary.is_file() and libdir.is_dir():
            return binary, libdir, icd
    return None


def reexec_with_mpv_libs() -> None:
    """Riavvia il processo con DYLD_LIBRARY_PATH: dyld lo legge solo all'avvio."""
    if sys.platform != "darwin":
        return
    if os.environ.get(_REEXEC_FLAG) == "1":
        return
    paths = mpv_bundle_paths()
    if paths is None:
        return
    _binary, libdir, icd = paths
    env = os.environ.copy()
    current = env.get("DYLD_LIBRARY_PATH", "")
    lib = str(libdir)
    if lib not in current.split(":"):
        env["DYLD_LIBRARY_PATH"] = lib if not current else f"{lib}:{current}"
    if icd.is_file():
        env["VK_ICD_FILENAMES"] = str(icd)
    env[_REEXEC_FLAG] = "1"
    os.execve(sys.executable, sys.argv, env)


def prepare_libmpv_env() -> None:
    """Imposta l'ICD Vulkan prima di inizializzare mpv."""
    paths = mpv_bundle_paths()
    if paths is None:
        return
    _binary, _libdir, icd = paths
    if icd.is_file():
        os.environ.setdefault("VK_ICD_FILENAMES", str(icd))


_LIB: ctypes.CDLL | None = None


def load_libmpv() -> ctypes.CDLL:
    """Carica il binario mpv come libreria e dichiara le firme usate."""
    global _LIB
    if _LIB is not None:
        return _LIB
    paths = mpv_bundle_paths()
    if paths is None:
        raise RuntimeError("mpv.app non trovato per l'anteprima incorporata")
    binary, _libdir, _icd = paths
    prepare_libmpv_env()
    lib = ctypes.CDLL(str(binary), mode=ctypes.RTLD_GLOBAL)
    lib.mpv_create.restype = ctypes.c_void_p
    lib.mpv_initialize.argtypes = [ctypes.c_void_p]
    lib.mpv_initialize.restype = ctypes.c_int
    lib.mpv_set_option.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    lib.mpv_set_option.restype = ctypes.c_int
    lib.mpv_set_option_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.mpv_set_option_string.restype = ctypes.c_int
    lib.mpv_command.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]
    lib.mpv_command.restype = ctypes.c_int
    lib.mpv_set_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lib.mpv_set_property_string.restype = ctypes.c_int
    lib.mpv_set_property.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    lib.mpv_set_property.restype = ctypes.c_int
    lib.mpv_get_property.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    lib.mpv_get_property.restype = ctypes.c_int
    lib.mpv_get_property_string.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.mpv_get_property_string.restype = ctypes.c_void_p
    lib.mpv_observe_property.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint64,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    lib.mpv_observe_property.restype = ctypes.c_int
    lib.mpv_wait_event.argtypes = [ctypes.c_void_p, ctypes.c_double]
    lib.mpv_wait_event.restype = ctypes.POINTER(_MpvEvent)
    lib.mpv_free.argtypes = [ctypes.c_void_p]
    lib.mpv_terminate_destroy.argtypes = [ctypes.c_void_p]
    lib.mpv_error_string.argtypes = [ctypes.c_int]
    lib.mpv_error_string.restype = ctypes.c_char_p
    lib.mpv_render_context_create.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    lib.mpv_render_context_create.restype = ctypes.c_int
    lib.mpv_render_context_set_update_callback.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    lib.mpv_render_context_render.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    lib.mpv_render_context_render.restype = ctypes.c_int
    lib.mpv_render_context_free.argtypes = [ctypes.c_void_p]
    _LIB = lib
    return lib


def _as_text(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


class LibMpvClient:
    """Canale verso libmpv con la stessa forma di call/take_events dell'IPC."""

    def __init__(self) -> None:
        self._lib = load_libmpv()
        self._handle: int | None = None
        self._lock = threading.Lock()
        self._events: list[dict] = []
        self._jobs: queue.Queue[
            tuple[tuple[object, ...], queue.Queue[dict | BaseException]] | None
        ] = queue.Queue()
        self._worker = threading.Thread(
            target=self._worker_loop, name="libmpv-cmd", daemon=True
        )
        self._worker.start()
        self._main_ident = threading.main_thread().ident
        self._render_ctx: int | None = None
        self._get_proc_cb = None
        self._update_cb = None
        self._node_keepalive: list[object] = []

    def start(self, options: dict[str, object], wid: int | None = None) -> None:
        """Crea il lettore e lo inizializza. wid è opzionale."""
        handle = self._lib.mpv_create()
        if not handle:
            raise RuntimeError("mpv_create fallito")
        self._handle = handle
        if wid:
            wid_value = ctypes.c_int64(int(wid))
            err = self._lib.mpv_set_option(
                handle, b"wid", _MPV_FORMAT_INT64, ctypes.byref(wid_value)
            )
            if err < 0:
                raise RuntimeError(self._error(err))
        for key, value in options.items():
            err = self._lib.mpv_set_option_string(
                handle, key.encode("utf-8"), _as_text(value).encode("utf-8")
            )
            if err < 0:
                logger.warning("opzione libmpv %s rifiutata: %s", key, self._error(err))
        self._pump_cocoa()
        err = self._lib.mpv_initialize(handle)
        if err < 0:
            raise RuntimeError(self._error(err))
        self._pump_cocoa()

    def create_renderer(self, get_proc_address) -> None:
        """Crea il contesto OpenGL: va chiamato sul thread che ha il contesto Qt."""
        if self._handle is None:
            raise RuntimeError("libmpv chiuso")
        if self._render_ctx is not None:
            return

        def _get_proc(_ctx, name):
            if not name:
                return None
            try:
                address = get_proc_address(name)
            except Exception:
                return 0
            return int(address) if address else 0

        self._get_proc_cb = _GetProcAddress(_get_proc)
        init_params = _MpvOpenGLInitParams(self._get_proc_cb, None)
        api_type = ctypes.create_string_buffer(_MPV_RENDER_API_TYPE_OPENGL)
        params = (_MpvRenderParam * 3)(
            _MpvRenderParam(
                _MPV_RENDER_PARAM_API_TYPE,
                ctypes.cast(api_type, ctypes.c_void_p),
            ),
            _MpvRenderParam(
                _MPV_RENDER_PARAM_OPENGL_INIT_PARAMS,
                ctypes.cast(ctypes.pointer(init_params), ctypes.c_void_p),
            ),
            _MpvRenderParam(_MPV_RENDER_PARAM_INVALID, None),
        )
        render_ctx = ctypes.c_void_p()
        err = self._lib.mpv_render_context_create(
            ctypes.byref(render_ctx), self._handle, params
        )
        if err < 0:
            raise RuntimeError(self._error(err))
        self._render_ctx = render_ctx.value
        # I buffer devono restare vivi durante la create: li si tiene sul client.
        self._render_init_params = init_params
        self._render_api_type = api_type
        self._render_params = params

    def set_render_update_callback(self, callback) -> None:
        """mpv chiede un nuovo fotogramma: il callback arriva da un thread mpv."""
        if self._render_ctx is None:
            return

        def _on_update(_ctx) -> None:
            callback()

        self._update_cb = _RenderUpdateFn(_on_update)
        self._lib.mpv_render_context_set_update_callback(
            self._render_ctx, self._update_cb, None
        )

    def render_frame(self, fbo: int, width: int, height: int) -> None:
        """Disegna il fotogramma corrente nel framebuffer Qt."""
        if self._render_ctx is None or width <= 0 or height <= 0:
            return
        fbo_params = _MpvOpenGLFbo(int(fbo), int(width), int(height), 0)
        flip_y = ctypes.c_int(1)
        params = (_MpvRenderParam * 3)(
            _MpvRenderParam(
                _MPV_RENDER_PARAM_OPENGL_FBO,
                ctypes.cast(ctypes.pointer(fbo_params), ctypes.c_void_p),
            ),
            _MpvRenderParam(
                _MPV_RENDER_PARAM_FLIP_Y,
                ctypes.cast(ctypes.pointer(flip_y), ctypes.c_void_p),
            ),
            _MpvRenderParam(_MPV_RENDER_PARAM_INVALID, None),
        )
        self._lib.mpv_render_context_render(self._render_ctx, params)

    def free_renderer(self) -> None:
        """Libera il contesto OpenGL prima di distruggere mpv."""
        if self._render_ctx is None:
            return
        self._lib.mpv_render_context_set_update_callback(self._render_ctx, None, None)
        self._lib.mpv_render_context_free(self._render_ctx)
        self._render_ctx = None
        self._update_cb = None
        self._get_proc_cb = None

    def call(self, *args: object, timeout: float = 0.8) -> dict:
        """Esegue un comando IPC-equivalente e restituisce {error, data}."""
        if threading.current_thread() is self._worker:
            return self._call_now(*args)
        return self._submit(args, timeout)

    def _submit(self, args: tuple[object, ...], timeout: float) -> dict:
        """Un solo thread entra in libmpv; il thread Qt pompa Cocoa mentre aspetta."""
        done: queue.Queue[dict | BaseException] = queue.Queue()
        self._jobs.put((args, done))
        pump = threading.current_thread().ident == self._main_ident
        deadline = time.monotonic() + max(timeout, 0.2)
        while True:
            if pump:
                self._pump_cocoa()
            try:
                result = done.get(timeout=0.02)
            except queue.Empty:
                if time.monotonic() >= deadline:
                    raise TimeoutError(args)
                continue
            if isinstance(result, BaseException):
                raise result
            return result

    def _call_from_main(self, args: tuple[object, ...], timeout: float) -> dict:
        """Dal thread Qt non si entra in mpv: Cocoa resterebbe in deadlock."""
        return self._submit(args, timeout)

    def _worker_loop(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            args, done = item
            try:
                done.put(self._call_now(*args))
            except BaseException as exc:  # noqa: BLE001
                done.put(exc)

    def _call_now(self, *args: object) -> dict:
        with self._lock:
            if self._handle is None:
                raise RuntimeError("libmpv chiuso")
            if not args:
                return {"error": "invalid parameter"}
            op = str(args[0])
            if op == "get_property" and len(args) >= 2:
                return self._get_property(str(args[1]))
            if op == "set_property" and len(args) >= 3:
                return self._set_property(str(args[1]), args[2])
            if op == "observe_property" and len(args) >= 3:
                return self._observe(int(args[1]), str(args[2]))
            if op == "quit":
                return {"error": "success"}
            if op == "__destroy__":
                handle = self._handle
                self._handle = None
                if handle is not None:
                    self._lib.mpv_terminate_destroy(handle)
                return {"error": "success"}
            if op == "__take_events__":
                self._drain_events()
                events = self._events
                self._events = []
                return {"error": "success", "data": events}
            encoded = [str(item).encode("utf-8") for item in args]
            argv = (ctypes.c_char_p * (len(encoded) + 1))(*encoded, None)
            err = self._lib.mpv_command(self._handle, argv)
            if err < 0:
                return {"error": self._error(err)}
            return {"error": "success"}

    def take_events(self) -> list[dict]:
        """Ritira gli eventi di proprietà già arrivati."""
        if threading.current_thread() is self._worker:
            with self._lock:
                self._drain_events()
                events = self._events
                self._events = []
                return events
        reply = self._submit(("__take_events__",), 0.8)
        data = reply.get("data")
        return data if isinstance(data, list) else []

    def _pump_cocoa(self) -> None:
        """Su macOS mpv usa il thread principale: senza eventi Qt resta in attesa."""
        try:
            from PyQt6.QtWidgets import QApplication
        except ImportError:
            app = None
        else:
            app = QApplication.instance()
        if app is not None:
            app.processEvents()
        if sys.platform != "darwin":
            return
        try:
            cf = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
            )
            cf.CFRunLoopRunInMode.argtypes = [
                ctypes.c_void_p,
                ctypes.c_double,
                ctypes.c_bool,
            ]
            cf.CFRunLoopRunInMode.restype = ctypes.c_int32
            mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")
            cf.CFRunLoopRunInMode(mode, 0.01, True)
        except Exception:
            return

    def close(self) -> None:
        """Distrugge il lettore in-process senza bloccare Cocoa sul thread Qt."""
        if self._handle is None and not self._worker.is_alive():
            return
        if threading.current_thread().ident == self._main_ident:
            self.free_renderer()
        try:
            if threading.current_thread() is self._worker:
                self._call_now("__destroy__")
            else:
                self._submit(("__destroy__",), 2.0)
        except Exception as exc:  # noqa: BLE001
            logger.warning("chiusura libmpv: %s", exc)
        self._jobs.put(None)
        self._worker.join(timeout=1.0)

    def _get_property(self, name: str) -> dict:
        raw = self._lib.mpv_get_property_string(self._handle, name.encode("utf-8"))
        if not raw:
            flag = ctypes.c_int()
            err = self._lib.mpv_get_property(
                self._handle, name.encode("utf-8"), _MPV_FORMAT_FLAG, ctypes.byref(flag)
            )
            if err >= 0:
                return {"error": "success", "data": bool(flag.value)}
            number = ctypes.c_double()
            err = self._lib.mpv_get_property(
                self._handle, name.encode("utf-8"), _MPV_FORMAT_DOUBLE, ctypes.byref(number)
            )
            if err >= 0:
                return {"error": "success", "data": float(number.value)}
            return {"error": "property unavailable"}
        text = ctypes.cast(raw, ctypes.c_char_p).value.decode("utf-8", "replace")
        self._lib.mpv_free(raw)
        return {"error": "success", "data": _coerce_property(text)}

    def _set_property(self, name: str, value: object) -> dict:
        if isinstance(value, (list, tuple)):
            return self._set_property_list(name, list(value))
        err = self._lib.mpv_set_property_string(
            self._handle, name.encode("utf-8"), _as_text(value).encode("utf-8")
        )
        if err < 0:
            return {"error": self._error(err)}
        return {"error": "success"}

    def _set_property_list(self, name: str, items: list[object]) -> dict:
        """Passa un elenco nativo: json.dumps diventerebbe un unico nome file."""
        encoded = [str(item).encode("utf-8") for item in items]
        nodes = (_MpvNode * len(encoded))() if encoded else None
        if nodes is not None:
            for index, raw in enumerate(encoded):
                nodes[index].format = _MPV_FORMAT_STRING
                nodes[index].u.string = raw
        node_list = _MpvNodeList(len(encoded), nodes, None)
        root = _MpvNode()
        root.format = _MPV_FORMAT_NODE_ARRAY
        root.u.list = ctypes.pointer(node_list)
        self._node_keepalive = [encoded, nodes, node_list, root]
        err = self._lib.mpv_set_property(
            self._handle,
            name.encode("utf-8"),
            _MPV_FORMAT_NODE,
            ctypes.byref(root),
        )
        self._node_keepalive = []
        if err < 0:
            return {"error": self._error(err)}
        return {"error": "success"}

    def _observe(self, reply_id: int, name: str) -> dict:
        err = self._lib.mpv_observe_property(
            self._handle, reply_id, name.encode("utf-8"), _observe_format(name)
        )
        if err < 0:
            return {"error": self._error(err)}
        return {"error": "success"}

    def _drain_events(self) -> None:
        if self._handle is None:
            return
        while True:
            event_ptr = self._lib.mpv_wait_event(self._handle, 0)
            if not event_ptr:
                return
            event = event_ptr.contents
            if event.event_id == _MPV_EVENT_NONE:
                return
            if event.event_id == _MPV_EVENT_SHUTDOWN:
                return
            if event.event_id != _MPV_EVENT_PROPERTY_CHANGE or not event.data:
                continue
            prop = ctypes.cast(event.data, ctypes.POINTER(_MpvEventProperty)).contents
            name = prop.name.decode("utf-8", "replace") if prop.name else ""
            data = self._node_to_python(prop.format, prop.data)
            self._events.append(
                {
                    "event": "property-change",
                    "id": event.reply_userdata,
                    "name": name,
                    "data": data,
                }
            )

    def _node_to_python(self, fmt: int, data: int | None) -> object:
        if not data:
            return None
        if fmt == _MPV_FORMAT_FLAG:
            return bool(ctypes.cast(data, ctypes.POINTER(ctypes.c_int)).contents.value)
        if fmt == _MPV_FORMAT_INT64:
            return int(ctypes.cast(data, ctypes.POINTER(ctypes.c_int64)).contents.value)
        if fmt == _MPV_FORMAT_DOUBLE:
            return float(ctypes.cast(data, ctypes.POINTER(ctypes.c_double)).contents.value)
        if fmt == _MPV_FORMAT_STRING:
            raw = ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p)).contents.value
            return raw.decode("utf-8", "replace") if raw else ""
        return None

    def _error(self, err: int) -> str:
        raw = self._lib.mpv_error_string(err)
        if not raw:
            return f"errore mpv {err}"
        return raw.decode("utf-8", "replace")


def _observe_format(name: str) -> int:
    if name in {"time-pos", "duration"}:
        return _MPV_FORMAT_DOUBLE
    if name in {"eof-reached", "pause", "mute"}:
        return _MPV_FORMAT_FLAG
    return _MPV_FORMAT_STRING


def _coerce_property(text: str) -> object:
    if text in {"yes", "true"}:
        return True
    if text in {"no", "false"}:
        return False
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        pass
    if text.startswith("{") or text.startswith("["):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
    return text
