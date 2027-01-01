"""Widget nero per embed nativo dell'output video."""

import sys
import time
from collections.abc import Callable

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QSizePolicy, QWidget

if sys.platform == "darwin":
    from PyQt6.QtOpenGLWidgets import QOpenGLWidget
else:
    QOpenGLWidget = QWidget  # type: ignore[misc,assignment]


class VideoOutputWidget(QOpenGLWidget if sys.platform == "darwin" else QWidget):
    """Area video: su Windows HWND, su macOS fotogrammi libmpv nel widget Qt."""

    clicked = pyqtSignal()
    frame_ready = pyqtSignal()
    _VLC_RESIZE_DEBOUNCE_MS = 150

    def __init__(self, *, min_height: int = 200) -> None:
        """Inizializza l'area video."""
        super().__init__()
        if sys.platform == "win32":
            self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
            self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.setMinimumHeight(min_height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet("background-color: #000000;")
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._vlc_resize_callback: Callable[[QWidget], None] | None = None
        self._last_vlc_size = (0, 0)
        self._vlc_resize_timer = QTimer(self)
        self._vlc_resize_timer.setSingleShot(True)
        self._vlc_resize_timer.setInterval(self._VLC_RESIZE_DEBOUNCE_MS)
        self._vlc_resize_timer.timeout.connect(self._emit_vlc_resize)
        self._last_click_at = 0.0
        self._mpv_client = None
        self.frame_ready.connect(self.update)

    @property
    def mpv_client(self) -> object | None:
        """Lettore libmpv collegato, oppure None."""
        return self._mpv_client

    def set_vlc_resize_callback(
        self, callback: Callable[[QWidget], None] | None
    ) -> None:
        """Registra callback per riallineare l'HWND VLC dopo un resize del widget."""
        self._vlc_resize_callback = callback
        self._last_vlc_size = (0, 0)

    def attach_mpv(self, client) -> None:
        """Collega il lettore libmpv: il video viene disegnato in questo widget."""
        self._mpv_client = client
        if sys.platform == "darwin" and self.isValid():
            self.makeCurrent()
            self._ensure_renderer()
            self.doneCurrent()
            self.update()

    def detach_mpv(self) -> None:
        """Scollega il lettore e libera il contesto OpenGL."""
        client = self._mpv_client
        self._mpv_client = None
        if client is None or sys.platform != "darwin":
            return
        if self.isValid():
            self.makeCurrent()
            client.free_renderer()
            self.doneCurrent()
        else:
            client.free_renderer()

    def initializeGL(self) -> None:
        """Prepara il renderer mpv appena Qt ha il contesto OpenGL."""
        self._ensure_renderer()

    def paintGL(self) -> None:
        """Disegna il fotogramma corrente, oppure lascia il fondo nero."""
        client = self._mpv_client
        if client is None or sys.platform != "darwin":
            return
        ratio = float(self.devicePixelRatioF())
        width = max(1, int(self.width() * ratio))
        height = max(1, int(self.height() * ratio))
        client.render_frame(int(self.defaultFramebufferObject()), width, height)

    def _ensure_renderer(self) -> None:
        """Crea il contesto di rendering mpv se il lettore è già collegato."""
        client = self._mpv_client
        if client is None or sys.platform != "darwin":
            return
        from PyQt6.QtGui import QOpenGLContext

        def get_proc_address(name: bytes) -> int:
            context = QOpenGLContext.currentContext()
            if context is None or not name:
                return 0
            label = name if isinstance(name, (bytes, bytearray)) else str(name).encode("ascii")
            address = context.getProcAddress(label)
            if address is None:
                return 0
            return int(address)

        client.create_renderer(get_proc_address)
        client.set_render_update_callback(self.frame_ready.emit)

    def mousePressEvent(self, event) -> None:
        """Un click sull'anteprima ingrandisce o ripristina il riquadro."""
        if event.button() == Qt.MouseButton.LeftButton:
            now = time.monotonic()
            if now - self._last_click_at >= 0.25:
                self._last_click_at = now
                self.clicked.emit()
        super().mousePressEvent(event)

    def resizeEvent(self, event) -> None:
        """Pianifica il riaggancio VLC (debounced) per evitare tempeste di set_hwnd."""
        super().resizeEvent(event)
        if (
            self._vlc_resize_callback is not None
            and self.width() > 0
            and self.height() > 0
        ):
            self._vlc_resize_timer.start()

    def _emit_vlc_resize(self) -> None:
        """Riaggancia VLC solo se le dimensioni sono cambiate in modo significativo."""
        if self._vlc_resize_callback is None:
            return
        size = (self.width(), self.height())
        if size[0] <= 0 or size[1] <= 0:
            return
        last_w, last_h = self._last_vlc_size
        if abs(size[0] - last_w) < 4 and abs(size[1] - last_h) < 4:
            return
        self._last_vlc_size = size
        self._vlc_resize_callback(self)
