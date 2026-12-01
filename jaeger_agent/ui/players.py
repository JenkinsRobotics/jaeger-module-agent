"""Virtual players: looks shown beside the avatar, each on a body and a stream of its own.

    players = Players(most=4)
    row = players.open("vita/nori_demo", size=256)     # {id, look, size, fps, viewer, status, offers}
    row = players.open("asset:assets/math/rainbow.py") # one asset file, the same way
    players.control(row["id"], "emotion", "joy")
    players.close(row["id"])

A player shares nothing with the app's avatar (the body the agent speaks through, and the hardware reads): opening,
driving or closing one cannot change what the avatar shows. Each live look is a hidden browser on the GPU, which
is why there is a limit.
"""

import itertools
import threading


SIZES = range(32, 1025)
#: What a page may ask of an asset's player. Where a script's files and code may come from is never the page's to say
#: (modules/jaeger_animation.open_asset_body sets it).
ADAPTERS = {"image", "gif", "video", "sprite", "bitmap", "math", "mscript"}
PARAMS = {"cell", "grid", "src", "fit", "loop", "speed", "fg_rgb", "bg_rgb"}
ASSET = "asset:"


class PlayerError(ValueError):
    """A request that cannot be met; `code` is the HTTP status that says so."""

    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code


class Players:
    def __init__(self, face, most=4, popout=None):
        """popout: (address, title) -> None, opening a native window; None when the app has no windows of its own."""
        self.face, self.most, self._popout = face, most, popout
        self._generation = 0
        self._bodies, self._lock, self._ids, self._opening = (
            {},
            threading.RLock(),
            itertools.count(1),
            0,
        )

    def open(self, look, size=256, fps=30, params=None, adapter=None):
        """params, adapter: for an asset whose file name is not enough (one cell of a sprite sheet: adapter "sprite",
        params {"cell": 3, "grid": [4, 2]})."""
        if (
            not isinstance(look, str)
            or not isinstance(size, int)
            or size not in SIZES
            or not isinstance(fps, int)
            or not 1 <= fps <= 60
        ):
            raise PlayerError(
                "A player needs a look, a size from 32 to 1024 and a frame rate from 1 to 60"
            )
        if (params is not None and (not isinstance(params, dict) or set(params) - PARAMS)) or (
            adapter is not None and adapter not in ADAPTERS
        ):
            raise PlayerError(
                f"A page may name the player ({', '.join(sorted(ADAPTERS))}) and these values for it: {', '.join(sorted(PARAMS))}"
            )
        with self._lock:  # the slot is taken here; the body is opened outside, so closing another player never waits on it
            if len(self._bodies) + self._opening >= self.most:
                raise PlayerError(
                    f"{self.most} players are open, which is the most at once. Close one first.",
                    409,
                )
            generation = self._generation
            self._opening += 1
        body = None
        try:  # "asset:<path in this project>" plays one file; anything else is a look of a pack
            body = (
                self.face.open_asset_body(
                    look[len(ASSET) :],
                    width=size,
                    height=size,
                    fps=fps,
                    params=params,
                    adapter=adapter,
                )
                if look.startswith(ASSET)
                else self.face.open_pack_body(look, width=size, height=size, fps=fps)
            )
            body.start()
            with self._lock:
                if generation != self._generation:
                    raise PlayerError("The players were closed while this look was opening", 409)
                key = f"p{next(self._ids)}"
                self._bodies[key] = (look, body)
        except Exception as exc:
            if body:
                body.close()
            if isinstance(exc, (ValueError, OSError)):
                raise PlayerError(str(exc), getattr(exc, "code", 400)) from exc
            raise
        finally:
            with self._lock:
                self._opening -= 1
        return self._row(key)

    def _row(self, key):
        look, body = self._body(key)
        return {
            "id": key,
            "look": look,
            "size": body.channel.width,
            "fps": body.channel.fps,
            "viewer": body.viewer,
            "status": body.status,
            "offers": body.manifest["capabilities"],
        }  # as known now: the page fills them in when it has loaded

    def _body(self, key):
        try:
            return self._bodies[key]
        except KeyError:
            raise PlayerError(f"No player {key}", 404) from None

    def list(self):
        with self._lock:
            return [self._row(key) for key in self._bodies]

    def control(self, key, op, value=None):
        return self._body(key)[1].control(op, value, 30000)

    def popout(self, key):
        """The player in a window of its own. False when the app cannot open one: the page then opens a browser window."""
        look, body = self._body(key)
        if self._popout is None:
            return False
        self._popout(body.viewer, f"{look} · {body.channel.width} × {body.channel.height}")
        return True

    def close(self, key):
        with self._lock:
            _look, body = self._body(key)
            del self._bodies[key]
        body.close()

    def close_all(self):
        with self._lock:
            self._generation += 1
            bodies, self._bodies = self._bodies, {}
        for _look, body in bodies.values():
            body.close()
