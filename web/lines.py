"""Complete lines of a file that only grows (transcripts, out.json), one at a time from an offset.

A whole-file read followed by a split holds several times the size of the file at once, in the malloc arena of the
thread that serves the request: once freed, much of it is not returned to the system (docs/pitfalls.md)."""


class Lines:
    """Iterate to get the lines (bytes, without their newline); `offset` = byte after the last line given. The line being
    written (no newline yet) is not given: start again from `offset` later."""

    def __init__(self, path, offset=0):
        self.path, self.offset = path, offset

    def __iter__(self):
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            for raw in f:
                if not raw.endswith(b"\n"):
                    return
                self.offset += len(raw)
                yield raw[:-1]
