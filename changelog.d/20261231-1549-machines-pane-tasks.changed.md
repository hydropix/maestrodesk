- Card « Machines »: the pane no longer shows the resources of the PC (CPU, memory, GPU, disk) nor the alerts already on its row; their
  details are on hover of the gauges and of the third line of the row. It keeps the name, the commands, the line of the quotas (share
  and reset, 5 h and week) and what waits for a click. The « Tasks » tab is open at first and at each change of PC, and no longer
  repeats the tasks shown as tiles. Cards of detached PCs unchanged. **Upgrading**: deploy `web`, restart `maestro-web`, reload the
  pages. See [docs/machines-card.md](docs/machines-card.md).
