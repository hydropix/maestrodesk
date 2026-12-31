- Desk: a request that fails for a reason nothing foresees gets an answer (500, details in the journal) instead of a cut connection; a
  body that is not a JSON object is refused (400); a disk error no longer reads "notifications unavailable" everywhere.
  **Upgrading**: deploy `web`, restart `maestro-web`. See [docs/architecture.md](docs/architecture.md#errors-of-the-desk).
