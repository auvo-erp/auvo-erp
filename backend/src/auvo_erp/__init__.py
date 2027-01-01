"""AuVo ERP – modularer Kern."""

import os
import time

__version__ = "0.101.0"

# AuVo rechnet in deutscher Zeit, auch auf einem Server in UTC (seit 0.100.1): `TZ` gilt für
# `date.today()` und `astimezone()`, `PGTZ` übernimmt libpq für jede Datenbankverbindung
# (`current_date`, `date(created_at)` und die Zeitzone gelesener Zeitstempel).
os.environ["TZ"] = os.environ["PGTZ"] = "Europe/Berlin"
if hasattr(time, "tzset"):  # nicht unter Windows
    time.tzset()
