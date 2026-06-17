import json
import time
from io import StringIO
from django.conf import settings
from django.db import transaction
from django.core.management import call_command
from django.shortcuts import get_object_or_404, render
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from django.views import View
from django.http import JsonResponse, StreamingHttpResponse
from .crypto import verify_nostr_event
from .models import RideRequest, RideBid, ActiveRideSession


@method_decorator(csrf_exempt, name='dispatch')
class NostrIngestWebhookView(View):
    """
    Unified headless ingestion gateway for Kind 20260 (Hails) and Kind 20261 (Bids).
    """
    def post(self, request, *args, **kwargs):
        try:
            body_data = json.loads(request.body.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse({"valid": False, "error": "Invalid JSON raw payload request context."}, status=400)

        # Cryptographic check
        is_valid, error_msg = verify_nostr_event(body_data)
        if not is_valid:
            return JsonResponse({"valid": False, "error": f"Cryptographic rejection: {error_msg}"}, status=401)

        kind = int(body_data["kind"])

        # Pipeline A: Process Ride Hail Request (Kind 20260)
        if kind == 20260:
            return self._handle_ride_request(body_data)

        # Pipeline B: Process Driver Bid Offer (Kind 20261)
        elif kind == 20261:
            return self._handle_driver_bid(body_data)

        return JsonResponse({"valid": False, "error": f"Unsupported protocol kind: {kind}"}, status=400)

    def _handle_ride_request(self, event):
        event_id = event["id"]

        # Idempotency block shortcut
        if RideRequest.objects.filter(nostr_event_id=event_id).exists():
            return JsonResponse({"valid": True, "status": "duplicate", "message": "Ride request transaction already indexed."})

        # Parse required tags
        tags = event.get("tags", [])
        geohash = ""
        max_fare_sats = 0

        for tag in tags:
            if isinstance(tag, list) and len(tag) >= 2:
                if tag[0] == "g":
                    geohash = str(tag[1])
                elif tag[0] == "max_fare_sats":
                    try:
                        max_fare_sats = int(tag[1])
                    except ValueError:
                        pass

        if not geohash:
            return JsonResponse({"valid": False, "error": "Missing mandatory location geographic bounding hash ('g' tag)."}, status=400)

        # Persist to active marketplace cache
        RideRequest.objects.create(
            nostr_event_id=event_id,
            rider_pubkey=event["pubkey"],
            geohash=geohash,
            max_fare_sats=max_fare_sats,
            status=RideRequest.Status.REQUESTED,
            raw_event=event
        )

        return JsonResponse({"valid": True, "event_id": event_id, "status": "indexed"})

    def _handle_driver_bid(self, event):
        event_id = event["id"]

        if RideBid.objects.filter(nostr_event_id=event_id).exists():
            return JsonResponse({"valid": True, "status": "duplicate", "message": "Bid offer already indexed."})

        tags = event.get("tags", [])
        target_request_id = ""
        fare_sats = 0
        pickup_minutes = 5  # canonical conservative default

        for tag in tags:
            if isinstance(tag, list) and len(tag) >= 2:
                if tag[0] == "e":
                    target_request_id = str(tag[1])
                elif tag[0] == "fare_sats":
                    try:
                        fare_sats = int(tag[1])
                    except ValueError:
                        pass
                elif tag[0] == "estimated_pickup_minutes":
                    try:
                        pickup_minutes = int(tag[1])
                    except ValueError:
                        pass

        if not target_request_id:
            return JsonResponse({"valid": False, "error": "Missing anchor request target identifier ('e' tag)."}, status=400)

        # Verify parent request existence inside our active window
        try:
            parent_request = RideRequest.objects.get(nostr_event_id=target_request_id)
        except RideRequest.DoesNotExist:
            return JsonResponse({"valid": False, "error": f"Target ride request {target_request_id} does not exist or has expired."}, status=404)

        if parent_request.status != RideRequest.Status.REQUESTED:
            return JsonResponse({"valid": False, "error": "Auction lifecycle context finalized. Bids no longer accepted."}, status=400)

        # Store offer parameters securely
        RideBid.objects.create(
            nostr_event_id=event_id,
            request=parent_request,
            driver_pubkey=event["pubkey"],
            fare_sats=fare_sats,
            estimated_pickup_minutes=pickup_minutes,
            status=RideBid.Status.PENDING,
            raw_event=event
        )

        return JsonResponse({"valid": True, "bid_id": event_id, "status": "submitted"})


def home_landing(request):
    """
    Dual-mode landing view. Deliver visual interactive development dashboard to browsers,
    or raw telemetry JSON tracking to machine API probes.
    """
    telemetry = {
        "status": "online",
        "protocol": "FUBER v1 Spec Ready",
        "take_rate": "0.0%",
        "identity_context": str(request.user),
        "geographic_scope": getattr(request, 'scope_context', None)
    }

    if "text/html" in request.META.get("HTTP_ACCEPT", ""):
        return render(request, "core/dashboard.html", {"telemetry": telemetry})

    return JsonResponse(telemetry)


class DriverMarketplaceFeedView(View):
    def get(self, request, *args, **kwargs):
        geohash_prefix = request.GET.get('geohash', '').strip()
        if not geohash_prefix:
            return JsonResponse({"valid": False, "error": "Query parameter 'geohash' is required for regional scoping."}, status=400)

        active_requests = RideRequest.objects.filter(
            status=RideRequest.Status.REQUESTED,
            geohash__startswith=geohash_prefix
        )

        requests_data = [
            {
                "nostr_event_id": req.nostr_event_id,
                "rider_pubkey": req.rider_pubkey,
                "geohash": req.geohash,
                "max_fare_sats": req.max_fare_sats,
                "created_at": req.created_at.isoformat()
            } for req in active_requests
        ]

        return JsonResponse({"valid": True, "requests": requests_data})


class RiderBidSelectionView(View):
    def get(self, request, event_id, *args, **kwargs):
        ride_request = get_object_or_404(RideRequest, nostr_event_id=event_id)
        bids = ride_request.bids.all()

        bids_data = [
            {
                "bid_event_id": b.nostr_event_id,
                "driver_pubkey": b.driver_pubkey,
                "fare_sats": b.fare_sats,
                "estimated_pickup_minutes": b.estimated_pickup_minutes,
                "status": b.status
            } for b in bids
        ]
        return JsonResponse({"valid": True, "request_status": ride_request.status, "bids": bids_data})

    def post(self, request, event_id, *args, **kwargs):
        try:
            body = json.loads(request.body.decode('utf-8'))
            winning_bid_id = body.get("bid_id")
        except (json.JSONDecodeError, AttributeError):
            return JsonResponse({"valid": False, "error": "Malformed JSON payload."}, status=400)

        if not winning_bid_id:
            return JsonResponse({"valid": False, "error": "Missing mandatory 'bid_id' property."}, status=400)

        try:
            with transaction.atomic():
                ride_request = RideRequest.objects.select_for_update().get(nostr_event_id=event_id)

                if ride_request.status != RideRequest.Status.REQUESTED:
                    return JsonResponse({"valid": False, "error": f"Cannot accept bids on a request in state: {ride_request.status}"}, status=400)

                winning_bid = ride_request.bids.select_for_update().get(nostr_event_id=winning_bid_id)

                ride_request.status = RideRequest.Status.MATCHED
                ride_request.save()

                winning_bid.status = RideBid.Status.ACCEPTED
                winning_bid.save()

                ride_request.bids.exclude(nostr_event_id=winning_bid_id).update(status=RideBid.Status.REJECTED)

                ephemeral_room = f"muc-ride-{ride_request.nostr_event_id[:16]}-{winning_bid.driver_pubkey[:16]}@conference.iyou.me"

                session = ActiveRideSession.objects.create(
                    request=ride_request,
                    winning_bid=winning_bid,
                    xmpp_room_jid=ephemeral_room
                )

                return JsonResponse({
                    "valid": True,
                    "status": "matched",
                    "xmpp_room_jid": session.xmpp_room_jid,
                    "message": "Auction complete. Handing off coordination to encrypted XMPP mesh layer."
                })

        except (RideRequest.DoesNotExist, RideBid.DoesNotExist):
            return JsonResponse({"valid": False, "error": "Target request or bid identifier invalid."}, status=404)


@method_decorator(csrf_exempt, name='dispatch')
class RideLifecycleTransitionView(View):
    def post(self, request, event_id, *args, **kwargs):
        try:
            body = json.loads(request.body.decode('utf-8'))
            action = body.get("action")
            actor_pubkey = body.get("pubkey")
        except Exception:
            return JsonResponse({"valid": False, "error": "Invalid request envelope context."}, status=400)

        with transaction.atomic():
            ride_request = RideRequest.objects.select_for_update().get(nostr_event_id=event_id)
            session = getattr(ride_request, 'active_session', None)

            if not session:
                return JsonResponse({"valid": False, "error": "No active session bound to this request context."}, status=400)

            if action == "pickup":
                if ride_request.status != RideRequest.Status.MATCHED:
                    return JsonResponse({"valid": False, "error": "Invalid lifecycle transition context."}, status=400)

                if actor_pubkey == ride_request.rider_pubkey:
                    session.rider_confirmed_pickup = True
                elif actor_pubkey == session.winning_bid.driver_pubkey:
                    session.driver_confirmed_pickup = True

                session.save()

                if session.rider_confirmed_pickup and session.driver_confirmed_pickup:
                    ride_request.status = RideRequest.Status.ACTIVE
                    ride_request.save()

                return JsonResponse({"valid": True, "request_status": ride_request.status})

            elif action == "complete":
                if ride_request.status != RideRequest.Status.ACTIVE:
                    return JsonResponse({"valid": False, "error": "Cannot complete a non-active trip transaction."}, status=400)

                ride_request.status = RideRequest.Status.COMPLETED
                ride_request.save()
                return JsonResponse({"valid": True, "request_status": ride_request.status, "message": "Trip finalized. Safe to trigger sovereign sync purge."})

        return JsonResponse({"valid": False, "error": "Unknown transition execution action target."}, status=400)


@method_decorator(csrf_exempt, name='dispatch')
class DevLocalPurgeTriggerView(View):
    """
    Development hatchway that executes the purge_settled_rides command from a web request.
    Strictly restricted to settings.DEBUG environments.
    """
    def post(self, request, *args, **kwargs):
        if not settings.DEBUG:
            return JsonResponse({"valid": False, "error": "Operation strictly prohibited in this environment context."}, status=403)

        out = StringIO()
        try:
            call_command('purge_settled_rides', stdout=out)
            command_output = out.getvalue()
            return JsonResponse({
                "valid": True,
                "status": "purged",
                "logs": command_output
            })
        except Exception as e:
            return JsonResponse({"valid": False, "error": f"Purge sweep execution failed: {str(e)}"}, status=500)


class MarketplaceEventStreamView(View):
    """
    Native Server-Sent Events (SSE) gateway that pipes live marketplace state
    mutations straight to connected client clients without periodic polling overhead.
    Usage: GET /api/marketplace/stream/?geohash=dp3wm
    """
    def get(self, request, *args, **kwargs):
        geohash_prefix = request.GET.get('geohash', '').strip()

        response = StreamingHttpResponse(
            self._event_generator(geohash_prefix),
            content_type='text/event-stream'
        )
        response['Cache-Control'] = 'no-cache'
        response['X-Accel-Buffering'] = 'no'
        return response

    def _event_generator(self, geohash_prefix):
        last_seen_request_id = 0
        last_seen_bid_id = 0

        yield "data: {\"event\": \"connected\", \"message\": \"Sovereign SSE Pipeline Linked\"}\n\n"

        while True:
            new_requests = RideRequest.objects.filter(
                id__gt=last_seen_request_id,
                geohash__startswith=geohash_prefix
            ).order_by('id')

            for req in new_requests:
                payload = {
                    "event": "new_request",
                    "nostr_event_id": req.nostr_event_id,
                    "rider_pubkey": req.rider_pubkey,
                    "geohash": req.geohash,
                    "max_fare_sats": req.max_fare_sats,
                    "status": req.status
                }
                yield f"data: {json.dumps(payload)}\n\n"
                last_seen_request_id = req.id

            new_bids = RideBid.objects.filter(id__gt=last_seen_bid_id).order_by('id')
            for bid in new_bids:
                payload = {
                    "event": "new_bid",
                    "bid_event_id": bid.nostr_event_id,
                    "target_request_id": bid.request.nostr_event_id,
                    "driver_pubkey": bid.driver_pubkey,
                    "fare_sats": bid.fare_sats,
                    "status": bid.status
                }
                yield f"data: {json.dumps(payload)}\n\n"
                last_seen_bid_id = bid.id

            time.sleep(1.0)
