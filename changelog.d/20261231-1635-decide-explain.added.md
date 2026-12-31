- "To decide": "Explain" next to "Other…" asks the Producer for more about a choice, typed, dictated or empty ("more details"), without
  answering: the card stays, marked "Explanation requested", and the reply shows above the choices (registry field `explanations`).
  See [docs/decision-explain.md](docs/decision-explain.md). **Upgrading**: deploy `web`, `dispatch`, `hook` and `modules`, restart
  `maestro-web` and `maestro-events`; add the rule of `prompts/producer.md` ("Explanations") to an instance that has its own instructions.
