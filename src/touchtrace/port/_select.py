"""Select native backends once, without probing devices or opening resources."""

import sys

__all__ = ["device", "native"]

if sys.platform == "darwin":
    from touchtrace.port.backends import darwin as device
elif sys.platform == "win32":
    from touchtrace.port.backends import windows as device
elif sys.platform.startswith("linux"):
    from touchtrace.port.backends import linux as device
else:
    raise RuntimeError(f"Unsupported platform: {sys.platform}")

if sys.platform == "win32":
    from touchtrace.port.backends import windows as native
else:
    from touchtrace.port.backends import posix as native
