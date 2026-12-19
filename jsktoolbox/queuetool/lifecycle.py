"""Worker lifecycle policies.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Make shutdown behavior explicit and inspectable.
"""

from enum import Enum


class ShutdownPolicy(str, Enum):
    """Define how pending messages are handled during worker shutdown."""

    # #[CONSTANTS]##############################################################
    DISCARD = "discard"
    DRAIN = "drain"
    REJECT_AND_DRAIN = "reject_and_drain"


# #[EOF]########################################################################
