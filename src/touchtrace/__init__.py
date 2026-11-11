"""TouchTrace — gives AI agents a physical finger to operate any phone."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("touchtrace")
except PackageNotFoundError:  # running from a source tree without install
    __version__ = "0.0.0+local"

__all__ = ["TouchTrace", "__version__"]


def __getattr__(name: str):
    # Defer the heavy import chain (cv2, numpy, pyserial, onnxruntime)
    # until someone actually touches the class. Lets `touchtrace --help`
    # and metadata-only imports stay cheap.
    if name == "TouchTrace":
        from touchtrace.core import TouchTrace as _P

        return _P
    raise AttributeError(f"module 'touchtrace' has no attribute {name!r}")
