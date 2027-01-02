# SPDX-License-Identifier: MIT
"""accounts-core: neutral domain core for the account/bank-balance domain (BACH, OCEAN).

Wave 1 ships bank account CRUD, CAMT balance import, and a privacy-safe
read-only transit projection. ``statements`` reads bookings and balances from a
file exported at the bank, ``forecast`` derives recurring payments and a
day-by-day balance from them. ``credits`` (Kredite) stays out of wave 1 -- a related but separate domain, see the ``accounts`` module docstring.
"""
from .accounts import (
    DB_ENV,
    TRANSIT_FIELDS,
    AccountStore,
    default_db_path,
    mask_iban,
    to_transit_row,
)
from .forecast import (
    everyday_per_day,
    find_recurring,
    monthly_sheet,
    project_balance,
    read_manual_entries,
    to_ics,
)
from .statements import merge_bookings, read_statement
from .transit_publisher import publish_transit_projection

__version__ = "0.1.4"
__all__ = [
    "DB_ENV",
    "TRANSIT_FIELDS",
    "AccountStore",
    "__version__",
    "default_db_path",
    "everyday_per_day",
    "find_recurring",
    "mask_iban",
    "merge_bookings",
    "monthly_sheet",
    "project_balance",
    "publish_transit_projection",
    "read_manual_entries",
    "read_statement",
    "to_ics",
    "to_transit_row",
]
