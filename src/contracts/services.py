"""Nexus Service contracts: one per domain that other domains call.

A caller holds only this definition and an Endpoint name. The Endpoint routes to
the owning domain's Namespace and Task Queue, so the caller never knows where, or
in how many processes, the other domain runs.
"""

from __future__ import annotations

import nexusrpc

from contracts.models import (
    ProfileResult,
    ProfileUpdate,
    Reservation,
    ReserveRequest,
    SendRequest,
    SendResult,
    Settlement,
    SettleRequest,
)


@nexusrpc.service
class ProfileService:
    update_profile: nexusrpc.Operation[ProfileUpdate, ProfileResult]


@nexusrpc.service
class OffersService:
    reserve_code: nexusrpc.Operation[ReserveRequest, Reservation]
    settle_code: nexusrpc.Operation[SettleRequest, Settlement]


@nexusrpc.service
class ActivationService:
    send_message: nexusrpc.Operation[SendRequest, SendResult]
