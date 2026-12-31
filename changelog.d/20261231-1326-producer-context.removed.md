- Desk, Producer's window: the size of its context and the "Clean up" button, with their explanations. The automatic cleanup
  (`MAESTRO_SESSION_RESET=auto`) is unchanged; the conversation still shows "handover note requested" and "New session". The reason
  of a failed cleanup is in the log of `maestro-web` and in `/api/state` (`session.last`). With `manual`, a cleanup is asked by
  `POST /api/session/reset`. `MAESTRO_CONTEXT_WINDOW` (scale of the gauge) is no longer read. **Upgrading**: deploy `dispatch`
  (texts) and `web` together, restart `maestro-web`, reload the pages, then render the Producer prompt. See
  [docs/session-cleanup.md](docs/session-cleanup.md#what-the-desk-shows).
