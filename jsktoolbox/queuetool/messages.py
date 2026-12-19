"""Message contracts for QueueTool.

Author:  Jacek 'Szumak' Kotlarski --<szumak@virthost.pl>
Created: 2026-12-19

Purpose: Define the domain-independent base contract for typed messages.
"""

from ..basetool import BClasses


class Message(BClasses):
    """Provide the marker and validation contract for application messages."""

    # #[PUBLIC METHODS]#########################################################
    def validate(self) -> None:
        """Validate the message before it is published.

        The default implementation accepts every message. Applications may
        override this method when their message has additional invariants.
        """


# #[EOF]########################################################################
