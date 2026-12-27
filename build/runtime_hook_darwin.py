"""Hook PyInstaller (macOS): certificati SSL per yt-dlp."""

import os
import sys

if sys.platform == "darwin" and getattr(sys, "frozen", False):
    try:
        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
        os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except ImportError:
        pass
