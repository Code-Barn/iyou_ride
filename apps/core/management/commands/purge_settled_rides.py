import json
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.timezone import now
from core.models import RideRequest, ActiveRideSession


class Command(BaseCommand):
    help = "Strips settled rides from the cloud cache database and generates structured JSON archives for iyou_home."

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Simulates the sweep compilation without executing deletions on Postgres tables.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        self.stdout.write(f"[{now().isoformat()}] Launching Sovereign Purge Pipeline Sweep...")

        with transaction.atomic():
            completed_rides = RideRequest.objects.select_for_update().filter(
                status=RideRequest.Status.COMPLETED
            )

            count = completed_rides.count()
            if count == 0:
                self.stdout.write(self.style.SUCCESS("No completed records requiring cache clearing."))
                return

            self.stdout.write(f"Found {count} finalized ride context networks to evacuate.")

            archive_ledger = []

            for ride in completed_rides:
                session = getattr(ride, 'active_session', None)
                winning_bid = session.winning_bid if session else None

                ride_payload = {
                    "request_event_id": ride.nostr_event_id,
                    "rider_pubkey": ride.rider_pubkey,
                    "geographic_zone": ride.geohash,
                    "max_fare_sats": ride.max_fare_sats,
                    "finalized_status": ride.status,
                    "raw_request_envelope": ride.raw_event,
                    "winning_bid_context": {
                        "bid_event_id": winning_bid.nostr_event_id,
                        "driver_pubkey": winning_bid.driver_pubkey,
                        "settled_fare_sats": winning_bid.fare_sats,
                        "raw_bid_envelope": winning_bid.raw_event
                    } if winning_bid else None,
                    "coordination_telemetry": {
                        "xmpp_room_jid": session.xmpp_room_jid,
                        "matched_at": session.matched_at.isoformat()
                    } if session else None
                }

                archive_ledger.append(ride_payload)

            self.stdout.write("--- COMPILED SOVEREIGN ARCHIVAL LEDGER ---")
            self.stdout.write(json.dumps(archive_ledger, indent=2))
            self.stdout.write("------------------------------------------")

            if not dry_run:
                self.stdout.write(self.style.WARNING("Executing permanent purge sweep across rows..."))
                # Delete sessions first to unblock PROTECT on winning_bid FK
                ActiveRideSession.objects.filter(request__in=completed_rides).delete()
                completed_rides.delete()
                self.stdout.write(self.style.SUCCESS(f"Successfully evicted {count} ride trees from cloud indexer."))
            else:
                self.stdout.write(self.style.NOTICE("[DRY RUN MODE] Table states preserved. Evacuation bypassed."))
