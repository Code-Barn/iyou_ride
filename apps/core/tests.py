import json
from io import StringIO
from django.test import TestCase, Client
from django.urls import reverse
from django.core.management import call_command
from core.auth import MyOIDCAuthenticationBackend
from .models import RideRequest, RideBid, ActiveRideSession


class FuberEcosystemMarketplaceTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.mock_rider = "aaaa000000000000000000000000000000000000000000000000000000000001"
        self.mock_driver = "bbbb000000000000000000000000000000000000000000000000000000000002"
        self.req_event_id = "1111111111111111111111111111111111111111111111111111111111111111"
        self.bid_event_id = "2222222222222222222222222222222222222222222222222222222222222222"

    def test_marketplace_ingestion_and_auction_lifecycle(self):
        ride_req = RideRequest.objects.create(
            nostr_event_id=self.req_event_id,
            rider_pubkey=self.mock_rider,
            geohash="dp3wm",
            max_fare_sats=25000,
            status=RideRequest.Status.REQUESTED
        )

        market_url = reverse('driver_marketplace') + "?geohash=dp3"
        response = self.client.get(market_url)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["valid"])
        self.assertEqual(len(data["requests"]), 1)
        self.assertEqual(data["requests"][0]["geohash"], "dp3wm")

        bid = RideBid.objects.create(
            nostr_event_id=self.bid_event_id,
            request=ride_req,
            driver_pubkey=self.mock_driver,
            fare_sats=22000,
            estimated_pickup_minutes=6,
            status=RideBid.Status.PENDING
        )

        accept_url = reverse('bid_accept', kwargs={"event_id": self.req_event_id})
        payload = {"bid_id": self.bid_event_id}

        accept_resp = self.client.post(
            accept_url,
            data=json.dumps(payload),
            content_type="application/json"
        )
        self.assertEqual(accept_resp.status_code, 200)

        ride_req.refresh_from_db()
        bid.refresh_from_db()

        self.assertEqual(ride_req.status, RideRequest.Status.MATCHED)
        self.assertEqual(bid.status, RideBid.Status.ACCEPTED)

        session = ActiveRideSession.objects.get(request=ride_req)
        self.assertIn("muc-ride-1111111111111111", session.xmpp_room_jid)


class SovereignPurgePipelineTests(TestCase):
    def setUp(self):
        self.mock_rider = "aaaa000000000000000000000000000000000000000000000000000000000001"
        self.mock_driver = "bbbb000000000000000000000000000000000000000000000000000000000002"
        self.req_id = "8888888888888888888888888888888888888888888888888888888888888888"
        self.bid_id = "9999999999999999999999999999999999999999999999999999999999999999"

    def test_purge_command_compiles_payload_and_evacuates_cache(self):
        ride_req = RideRequest.objects.create(
            nostr_event_id=self.req_id,
            rider_pubkey=self.mock_rider,
            geohash="dp3wm",
            max_fare_sats=30000,
            status=RideRequest.Status.COMPLETED
        )

        bid = RideBid.objects.create(
            nostr_event_id=self.bid_id,
            request=ride_req,
            driver_pubkey=self.mock_driver,
            fare_sats=28000,
            estimated_pickup_minutes=4,
            status=RideBid.Status.ACCEPTED
        )

        ActiveRideSession.objects.create(
            request=ride_req,
            winning_bid=bid,
            xmpp_room_jid="muc-ride-test@conference.iyou.me"
        )

        self.assertEqual(RideRequest.objects.filter(status=RideRequest.Status.COMPLETED).count(), 1)
        self.assertEqual(RideBid.objects.count(), 1)

        out = StringIO()
        call_command('purge_settled_rides', stdout=out)
        output_log = out.getvalue()

        self.assertIn("evacuate", output_log)
        self.assertIn("muc-ride-test@conference.iyou.me", output_log)
        self.assertIn("Successfully evicted 1 ride trees", output_log)

        self.assertEqual(RideRequest.objects.count(), 0)
        self.assertEqual(RideBid.objects.count(), 0)
        self.assertEqual(ActiveRideSession.objects.count(), 0)


class EcosystemIdentityProfileTests(TestCase):
    def test_oidc_backend_creates_valid_sovereign_profile_records(self):
        backend = MyOIDCAuthenticationBackend()
        mock_claims = {
            "sub": "did:key:z6Mkmockdidstringvalue9001",
            "email": "citizen@example.me",
            "nostr_pubkey": "cccc000000000000000000000000000000000000000000000000000000000003",
            "is_driver": True
        }

        user = backend.create_user(mock_claims)

        self.assertIsNotNone(user)
        self.assertFalse(user.has_usable_password())

        profile = user.identity_profile
        self.assertEqual(profile.decentralized_identifier, "did:key:z6Mkmockdidstringvalue9001")
        self.assertEqual(profile.nostr_public_key, "cccc000000000000000000000000000000000000000000000000000000000003")
        self.assertTrue(profile.is_verified_driver)
