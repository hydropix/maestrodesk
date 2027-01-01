- Languages: a new language for the screen is one file, `i18n/<lang>.json`, and no code. What it lacks is shown in English (it was in
  French), and a `lang` without a file is English everywhere (the texts were French while the page announced the other language).
  The sheet `lang.*` at the top of each file holds what differs from one language to another: decimal comma, quotes, dates, words
  of a recommendation. The texts of the modules `power` and `run` are in the same files, unchanged; the words of the spoken
  answers are in `modules/speak/answer_<lang>.json`, unchanged. `tools/i18n_check.py` checks the files and says what is left
  to translate. In English, costs and percentages written by the engine follow English ("$1.20", "71%"); nothing changes in
  French. **Upgrading**: deploy `dispatch`, `modules` and `web` together, restart `maestro-web` and `maestro-events`.
  See [docs/i18n.md](docs/i18n.md#adding-a-language).
