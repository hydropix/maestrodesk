# Module `aside` (on by default)

Throwaway side discussion on a text selection of the desk (button "Demander…"): `POST /api/m/aside/ask`; the button is shown only while the module is on.

- Modes: `haiku` and `sonnet` (the excerpt plus its message, document or task as context, no tools) and
  `full` (fork of the Producer's session, `--resume … --fork-session --no-session-persistence`).
- Nothing is written: neither in the Producer's conversation nor on disk. The page keeps the thread.
- Limits: 3 asides waiting at once (1 `full` at most), 3 s between two questions of one aside, request body
  400 kB.

Each question uses quota of the Producer's account. Turn it off with `"modules": ["-aside"]`.
