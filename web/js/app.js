function refreshAll() {
  refreshStatus();
  refreshNestStatus();
  refreshPcStatus();
  refreshKodiStatus(true);
}

updateDashClock();
setInterval(updateDashClock, 15000);
setInterval(() => {
  if (shouldPollKodi()) refreshKodiStatus(true);
}, 3000);
refreshAll();
