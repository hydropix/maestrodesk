"""Presence module, desk side: classify each active request (place, machine, device; lieu.py), expose `where`
in /api/presence, append the mention "(depuis : ...)" to the Director's messages for the Producer."""
import os
import sys

import lieu


def page_active(value):
    """Header X-Maestro-Active (s since the last interaction with the page): the Director is there."""
    try:
        return 0 <= float(value) < lieu.ACTIVE
    except (TypeError, ValueError):
        return False


def register(api):
    home = api.dispatch.HOME
    loc = lieu.Locator(
        os.environ.get("MAESTRO_PRESENCE_FILE", f"{home / 'web' / 'presence.json'}:{home / 'files' / 'presence.json'}"),
        os.environ.get("MAESTRO_LIEUX_FILE") or api.app.modules.instance_dir() / "lieux.json",
        machines=lambda: api.dispatch.load_config().get("machines") or {})

    def observe(handler, active):
        """Classify the request and update the current state; never blocking."""
        try:
            return loc.observe(handler.client_address[0], handler.headers, active)
        except Exception as e:  # noqa: BLE001  (detection must never prevent a send)
            print(f"presence: {e!r}", file=sys.stderr, flush=True)
            return None

    def note(text, data, handler):
        where = observe(handler, True)
        mention = loc.mention(where) if where else ""
        return (mention, loc.unmention) if mention else ""

    api.on_poll(lambda handler: observe(handler, page_active(handler.headers.get("X-Maestro-Active"))))
    api.on_send(note, order=90)  # last: app.unpaste strips it first
    api.extend("presence", "where", loc.current)
    api.export(loc)
