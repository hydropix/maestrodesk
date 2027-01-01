- English desk: the sign-in page (title, field, button, errors) and the manifest of the installed app follow the setting `lang`
  instead of being always English and always French; an app already installed stays the same. Leftover French in the names of the
  automatic box ("Evening of 8 Jan") and in the quotes of "Explain"; percentages, amounts and large numbers written the English
  way ("46%", "$1.20", "1.2M"); clumsy labels reworded. In French, only the sign-in page changes: it is now in French.
  **Upgrading**: deploy `dispatch` (texts) then `web`, restart `maestro-web`. See [docs/i18n.md](docs/i18n.md#desk).
