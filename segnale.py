"""Segnali di arresto composti (2/12, docs/APP_NATIVA.md «Messa in uso delle sole modifiche»).

L'arresto del servizio (recorder.stop_event) e il ritiro di una singola telecamera (impostazioni cambiate) sono cose
diverse: con l'arresto del servizio un evento aperto si chiude subito e allarme/automazioni non partono; con il ritiro
la telecamera finisce prima l'evento in corso e poi si ferma da sola. Dove serve soltanto «fermati» (sorgenti degli
eventi della camera, registrazione continua) basta uno dei due: Either.
"""
import threading
import time


class Either:
    """Come un threading.Event in sola lettura: alzato se almeno uno degli eventi e' alzato."""

    def __init__(self, *events: threading.Event | None):
        self.events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)

    def wait(self, timeout: float | None = None) -> bool:
        end = None if timeout is None else time.monotonic() + timeout
        while not self.is_set():
            step = 0.2 if end is None else min(0.2, end - time.monotonic())
            if step <= 0:
                break
            self.events[0].wait(step)
        return self.is_set()
