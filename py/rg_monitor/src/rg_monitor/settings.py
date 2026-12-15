"""The monitor's settings: the shared ones plus its own (same environment and .env)."""

from datetime import datetime

from rg_common.settings import Settings


class MonitorSettings(Settings):
    rg_run_start: datetime = datetime.fromisoformat("2027-01-04T00:00:00Z")  # sim day 1 starts
    rg_monitor_auto_close: bool = True  # RG_MONITOR_AUTO_CLOSE=0 turns the daily trigger off
    rg_live_start_day: int = 85  # the daily job runs from this sim day on (G1)
    rg_monitor_port: int = 9102

    @property
    def run_start_ms(self) -> int:
        return int(self.rg_run_start.timestamp() * 1000)
