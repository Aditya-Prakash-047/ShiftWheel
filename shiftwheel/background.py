"""Run something slow for a window without freezing it."""
from __future__ import annotations

import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .util import UserError, call_with_progress, keep, release


class _Sig(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(float)


class Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn, self.sig = fn, _Sig()

    def run(self):
        def tell(signal, value):
            try:
                signal.emit(value)
            except RuntimeError:        # the window was closed meanwhile
                pass
        try:
            result = call_with_progress(self.fn, lambda f: tell(self.sig.progress, float(f)))
        except UserError as e:
            tell(self.sig.failed, str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            tell(self.sig.failed, str(e) or e.__class__.__name__)
        else:
            tell(self.sig.done, result)


def start(fn, done, failed=lambda _msg: None, progress=None) -> Task:
    """fn() in the background, then done(result) or failed(message) on the UI thread. The callbacks
    should be methods of a window, so they are dropped when it closes."""
    t = Task(fn)
    t.sig.done.connect(done)
    t.sig.failed.connect(failed)
    if progress is not None:
        t.sig.progress.connect(progress)
    t.sig.done.connect(lambda _r: release(t))
    t.sig.failed.connect(lambda _m: release(t))
    QThreadPool.globalInstance().start(keep(t))
    return t
