"""AuVo rechnet in deutscher Zeit, auch wenn Server und Datenbank auf UTC stehen."""

import asyncio
import os
import subprocess
import sys

from sqlalchemy import text

from auvo_erp.db import make_engine

CODE = """
import auvo_erp
from datetime import UTC, datetime
print(datetime(2026, 1, 14, 23, 30, tzinfo=UTC).astimezone().date())
print(datetime(2026, 7, 14, 22, 30, tzinfo=UTC).astimezone().date())
"""


def test_programm_auf_server_in_utc():
    env = os.environ | {"TZ": "UTC", "PGTZ": "UTC"}
    out = subprocess.run(
        [sys.executable, "-c", CODE], env=env, capture_output=True, text=True, check=True
    )
    assert out.stdout.split() == ["2026-01-15", "2026-07-15"]


def test_datenbankverbindung(db_url):
    async def run():
        engine = make_engine(db_url)
        async with engine.connect() as conn:
            row = await conn.execute(
                text("SELECT current_setting('TimeZone'), date(timestamptz '2026-01-14 23:30Z')")
            )
            found = tuple(row.one())
        await engine.dispose()
        return found

    zone, day = asyncio.run(run())
    assert (zone, day.isoformat()) == ("Europe/Berlin", "2026-01-15")
