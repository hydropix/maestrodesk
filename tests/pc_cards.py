"""PCs in a card of their own (m:<machine>), for the browser tests that read or click that card. On a PC screen the desk
shows them in the card « Machines » (web/static/pc-list.js, tests/test_machines_card.py); each of them can be detached.
own_cards() detaches them all and takes the card « Machines » off the page, so that a selector finds one button, not two."""

OWN = """(() => { for (const m of D.machines) { pcs.out.add(m.name); sizes['m:' + m.name] = [580, 740]; }
  pcs.el.remove(); pcsRedraw(); })()"""


def own_cards(b, n, timeout=30):
    """To call after each load of the page, on a PC screen: n = number of machines."""
    b.wait(f"document.querySelectorAll('.pcs-ln').length === {n}", timeout)
    b.js(OWN)
    b.wait(f"document.querySelectorAll('.pc-own .machine').length === {n}")
