"""Project fixtures for the migrated Mochi screen tests; no installed robot required."""

from jaeger_agent.ui.robot.library import Library
from jaeger_agent.ui.robot.texts import Texts
from jaeger_agent.ui.players import Players as RealPlayers
from jaeger_agent.ui.screen import Screen as RealScreen

ROOT = None


class Face:
    def __getattr__(self, name):
        return getattr(Library(ROOT), name)


face = Face()


class Editable:
    ROOT = None

    def __getattr__(self, name):
        return getattr(Texts(self.ROOT or ROOT), name)


texts = Editable()


def Players(*args, **kwargs):
    return RealPlayers(face, *args, **kwargs)


def Screen(*args, **kwargs):
    return RealScreen(*args, root=ROOT, face=face, **kwargs)
