"""Who may talk to the screen's server: this app's own page, and nothing else.

The server listens on this machine only, but a browser on this machine will carry requests from any web page that
asks. Without this check a page elsewhere could type to the agent (which has tools), save files or restart the app.
Two things are required of every request:

  - it is addressed to this server by its own loopback name (a page that points another name at 127.0.0.1 is refused);
  - if it says which page sent it (Origin), that page is this server's own.

A program on this machine with no Origin (a display driver reading /hardware/stream, curl) is let through: it could
do worse without asking.
"""

LARGEST_POST = 1_000_000              # bytes: the longest thing a page sends is a file from the editors


def names(port):
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


def refused(headers, port):
    """Why this request is refused, or '' when it may go on."""
    if headers.get('Sec-Fetch-Site') == 'cross-site':
        return 'Cross-site browser requests are not allowed'
    own = names(port)
    if headers.get("Host") not in own:
        return "This server answers only to its own address on this machine"
    origin = headers.get("Origin")
    if origin and origin not in {f"http://{name}" for name in own}:
        return "This server answers only to its own page"
    return ""
