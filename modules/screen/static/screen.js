'use strict';
// Module screen (README.md): link on the card of a PC to the page that shows its screen (setting screen_urls).
// Addresses are checked by web.py; the core builds the link (new tab, no opener).
Maestro.modules.define('screen', (desk) => {
  desk.cardLink({
    id: 'screen',
    label: desk.t('ui.voir_lecran'),
    title: (m) => desk.t('ui.voir_lecran_de_0', m.place || m.name),
    href: (m, D) => (Object.hasOwn(D.screen_urls || {}, m.name) ? D.screen_urls[m.name] : ''),
  });
});
