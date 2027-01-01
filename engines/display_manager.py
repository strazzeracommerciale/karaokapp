"""Gestione schermi multipli e posizionamento finestra HDMI."""

import ctypes
import logging
import sys

from PyQt6.QtGui import QScreen
from PyQt6.QtWidgets import QApplication, QWidget

logger = logging.getLogger(__name__)

# Cocoa: la menu bar sta a 24 e gli extra di stato a 25.
_MACOS_LEVEL_ABOVE_MENU = 26
# mpv sul televisore sta a 27: il logo a riposo deve coprirlo prima dello stop.
_MACOS_LEVEL_ABOVE_VIDEO = 28
# NSWindowAnimationBehaviorNone: evita lo scorrimento della finestra tra gli schermi.
_MACOS_ANIMATION_NONE = 2
# CanJoinAllSpaces | Stationary | FullScreenAuxiliary: HDMI resta sul TV
# anche quando mpv è a schermo intero su un altro Space.
_MACOS_COLLECTION_TV = 1 | 16 | 256


class DisplayManager:
    """Rileva schermi disponibili e posiziona finestre su output esterni."""

    def get_screens(self) -> list[dict]:
        """Elenca gli schermi con index, nome e flag primario."""
        app = QApplication.instance()
        if app is None:
            return []
        screens: list[dict] = []
        for index, screen in enumerate(app.screens()):
            screens.append(
                {
                    "index": index,
                    "name": screen.name(),
                    "is_primary": screen == app.primaryScreen(),
                }
            )
        return screens

    def get_external_screen(self) -> QScreen | None:
        """Restituisce il primo schermo non primario, o None."""
        app = QApplication.instance()
        if app is None:
            return None
        primary = app.primaryScreen()
        for screen in app.screens():
            if screen != primary:
                return screen
        return None

    def has_external_screen(self) -> bool:
        """True se è collegato almeno un secondo schermo oltre al primario."""
        return self.get_external_screen() is not None

    def fullscreen_on(self, window: QWidget, screen: QScreen) -> None:
        """Porta la finestra a schermo intero sullo schermo indicato.

        Su Windows `showFullScreen()` usa lo schermo su cui la finestra si trova in
        quel momento. Per evitare che la finestra finisca sul primario, la si porta
        prima in stato normale, la si posiziona dentro la geometria dello schermo
        bersaglio (così l'handle nativo viene associato a quello schermo) e solo
        dopo si passa a schermo intero. Su macOS la finestra copre lo schermo
        senza fullscreen nativo, così resta visibile insieme a mpv.
        """
        window.setGeometry(screen.geometry())
        window.showNormal()
        handle = window.windowHandle()
        if handle is not None:
            handle.setScreen(screen)
        window.setGeometry(screen.geometry())
        if sys.platform == "darwin":
            # Il fullscreen nativo crea uno Space: mpv resta fuori e il TV non lo mostra.
            window.show()
            window.raise_()
            self.pin_window_to_screen(window, screen)
        else:
            window.showFullScreen()
        logger.debug("Fullscreen su schermo: %s", screen.name())

    def pin_window_to_screen(
        self, window: QWidget, screen: QScreen, *, above_video: bool = False
    ) -> None:
        """Tiene la finestra sullo schermo indicato, anche se Qt e Cocoa non coincidono."""
        window.setGeometry(screen.geometry())
        handle = window.windowHandle()
        if handle is not None:
            handle.setScreen(screen)
        window.setGeometry(screen.geometry())
        if sys.platform != "darwin":
            return
        self._macos_set_frame(window, screen)
        if above_video:
            self.raise_over_video(window)
        else:
            self.raise_over_system_chrome(window)

    def raise_over_system_chrome(self, window: QWidget) -> None:
        """Porta la finestra sopra menu bar e icone di stato sul Mac."""
        self._macos_set_level(window, _MACOS_LEVEL_ABOVE_MENU)

    def raise_over_video(self, window: QWidget) -> None:
        """Porta il logo HDMI sopra il filmato mpv del televisore."""
        self._macos_set_level(window, _MACOS_LEVEL_ABOVE_VIDEO)

    def _macos_set_level(self, window: QWidget, level: int) -> None:
        """Imposta il livello Cocoa della finestra, se siamo sul Mac."""
        if sys.platform != "darwin":
            return
        try:
            window.winId()
            view = ctypes.c_void_p(int(window.winId()))
            ns_window = _macos_msg(view, b"window")
            if ns_window:
                self._macos_prepare_window(ns_window)
                _macos_msg_long(ns_window, b"setLevel:", level)
        except (OSError, ValueError) as exc:
            logger.warning("Livello finestra macOS non aggiornato: %s", exc)

    def _macos_prepare_window(self, ns_window: ctypes.c_void_p) -> None:
        """Toglie l'animazione e tiene la finestra sullo Space del televisore."""
        _macos_msg_long(ns_window, b"setAnimationBehavior:", _MACOS_ANIMATION_NONE)
        _macos_msg_long(ns_window, b"setCollectionBehavior:", _MACOS_COLLECTION_TV)
        _macos_msg_bool(ns_window, b"setHidesOnDeactivate:", False)

    def order_front(self, window: QWidget) -> None:
        """Mostra la finestra senza attivarla, così Cocoa non la porta sul Mac."""
        if sys.platform != "darwin":
            window.raise_()
            return
        try:
            window.winId()
            view = ctypes.c_void_p(int(window.winId()))
            ns_window = _macos_msg(view, b"window")
            if ns_window:
                self._macos_prepare_window(ns_window)
                _macos_msg_none(ns_window, b"orderFrontRegardless")
        except (OSError, ValueError) as exc:
            logger.warning("Finestra macOS non portata in primo piano: %s", exc)

    def _macos_set_frame(self, window: QWidget, screen: QScreen) -> None:
        """Imposta il frame Cocoa: Qt da solo può lasciare la NSWindow fuori schermo."""
        try:
            window.winId()
            view = ctypes.c_void_p(int(window.winId()))
            ns_window = _macos_msg(view, b"window")
            if not ns_window:
                return
            self._macos_prepare_window(ns_window)
            frame = _macos_cocoa_frame(screen)
            _macos_msg_rect(ns_window, b"setFrame:display:", frame, True)
        except (OSError, ValueError) as exc:
            logger.warning("Frame finestra macOS non aggiornato: %s", exc)

    def move_window_to_screen(self, window: QWidget, screen_index: int) -> bool:
        """Porta la finestra a schermo intero sullo schermo con l'indice dato."""
        app = QApplication.instance()
        if app is None:
            logger.warning("QApplication non disponibile per move_window_to_screen")
            return False
        screens = app.screens()
        if screen_index < 0 or screen_index >= len(screens):
            logger.warning("Indice schermo non valido: %s", screen_index)
            return False
        self.fullscreen_on(window, screens[screen_index])
        return True

    def set_fullscreen_external(self, window: QWidget) -> bool:
        """Mostra la finestra a schermo intero sullo schermo esterno.

        Non ricade mai sul primario: se non c'è un secondo schermo restituisce
        False senza mostrare nulla, così il chiamante può annullare l'attivazione.
        """
        external = self.get_external_screen()
        if external is None:
            logger.warning("Nessuno schermo esterno: output esterno non attivato")
            return False
        self.fullscreen_on(window, external)
        return True


def _macos_lib() -> ctypes.CDLL:
    """Runtime Objective-C del Mac."""
    lib = ctypes.cdll.LoadLibrary("/usr/lib/libobjc.A.dylib")
    lib.objc_getClass.argtypes = [ctypes.c_char_p]
    lib.objc_getClass.restype = ctypes.c_void_p
    lib.sel_registerName.argtypes = [ctypes.c_char_p]
    lib.sel_registerName.restype = ctypes.c_void_p
    return lib


def _macos_sel(lib: ctypes.CDLL, name: bytes) -> ctypes.c_void_p:
    """Selettore Objective-C."""
    return lib.sel_registerName(name)


def _macos_msg(
    receiver: ctypes.c_void_p | int, selector: bytes
) -> ctypes.c_void_p | None:
    """Invia un messaggio Objective-C che restituisce un oggetto."""
    lib = _macos_lib()
    send = lib.objc_msgSend
    send.restype = ctypes.c_void_p
    send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    target = (
        receiver if isinstance(receiver, ctypes.c_void_p) else ctypes.c_void_p(receiver)
    )
    return send(target, _macos_sel(lib, selector))


def _macos_msg_long(receiver: ctypes.c_void_p, selector: bytes, value: int) -> None:
    """Invia un messaggio Objective-C con un intero con segno."""
    lib = _macos_lib()
    send = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(
        ("objc_msgSend", lib)
    )
    send(receiver, _macos_sel(lib, selector), value)


def _macos_msg_bool(receiver: ctypes.c_void_p, selector: bytes, value: bool) -> None:
    """Invia un messaggio Objective-C con un BOOL."""
    lib = _macos_lib()
    send = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(
        ("objc_msgSend", lib)
    )
    send(receiver, _macos_sel(lib, selector), value)


def _macos_msg_none(receiver: ctypes.c_void_p, selector: bytes) -> None:
    """Invia un messaggio Objective-C senza argomenti."""
    lib = _macos_lib()
    send = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", lib)
    )
    send(receiver, _macos_sel(lib, selector))


class _MacosRect(ctypes.Structure):
    """NSRect / CGRect in punti Cocoa."""

    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("w", ctypes.c_double),
        ("h", ctypes.c_double),
    ]


def _macos_cocoa_frame(screen: QScreen) -> _MacosRect:
    """Converte la geometria Qt dello schermo nel frame Cocoa (origine in basso)."""
    app = QApplication.instance()
    primary = app.primaryScreen() if app is not None else screen
    qt = screen.geometry()
    primary_h = (
        float(primary.geometry().height()) if primary is not None else float(qt.height())
    )
    cocoa_y = primary_h - float(qt.y()) - float(qt.height())
    return _MacosRect(float(qt.x()), cocoa_y, float(qt.width()), float(qt.height()))


def _macos_msg_rect(
    receiver: ctypes.c_void_p, selector: bytes, frame: _MacosRect, display: bool
) -> None:
    """Invia setFrame:display: alla NSWindow."""
    lib = _macos_lib()
    send = ctypes.CFUNCTYPE(
        None, ctypes.c_void_p, ctypes.c_void_p, _MacosRect, ctypes.c_bool
    )(("objc_msgSend", lib))
    send(receiver, _macos_sel(lib, selector), frame, display)
