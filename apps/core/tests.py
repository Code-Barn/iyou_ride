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


class PKCEAuthTests(TestCase):
    def test_generate_code_verifier_default_length(self):
        from core.auth_pkce import generate_code_verifier, CODE_VERIFIER_LENGTH
        v = generate_code_verifier()
        self.assertEqual(len(v), CODE_VERIFIER_LENGTH)

    def test_generate_code_verifier_custom_length(self):
        from core.auth_pkce import generate_code_verifier
        v = generate_code_verifier(86)
        self.assertEqual(len(v), 86)

    def test_generate_code_verifier_rejects_out_of_range(self):
        from core.auth_pkce import generate_code_verifier
        with self.assertRaises(ValueError):
            generate_code_verifier(10)
        with self.assertRaises(ValueError):
            generate_code_verifier(200)

    def test_compute_code_challenge_s256(self):
        from core.auth_pkce import compute_code_challenge
        v = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        c = compute_code_challenge(v, "S256")
        self.assertIsInstance(c, str)
        self.assertNotEqual(c, v)
        # deterministic: same verifier always produces same challenge
        self.assertEqual(compute_code_challenge(v, "S256"), c)

    def test_compute_code_challenge_plain(self):
        from core.auth_pkce import compute_code_challenge
        v = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        c = compute_code_challenge(v, "plain")
        self.assertEqual(c, v)

    def test_compute_code_challenge_rejects_unknown_method(self):
        from core.auth_pkce import compute_code_challenge
        with self.assertRaises(ValueError):
            compute_code_challenge("verifier", "invalid")

    def test_generate_pkce_pair_produces_valid_pair(self):
        from core.auth_pkce import generate_pkce_pair, verify_pkce, compute_code_challenge
        verifier, challenge = generate_pkce_pair()
        self.assertEqual(len(verifier), 64)
        self.assertEqual(challenge, compute_code_challenge(verifier))
        self.assertTrue(verify_pkce(verifier, challenge))

    def test_verify_pkce_rejects_wrong_verifier(self):
        from core.auth_pkce import generate_pkce_pair, verify_pkce
        verifier, challenge = generate_pkce_pair()
        self.assertFalse(verify_pkce("wrong-verifier", challenge))

    def test_prune_expired_verifiers_removes_stale(self):
        from core.auth_pkce import prune_expired_verifiers, VERIFIER_TTL_SECONDS
        now = 1_000_000
        session = {
            "oidc_states": {
                "state-old": {"nonce": "n1", "added_on": 0, "code_verifier": "v1"},
                "state-fresh": {"nonce": "n2", "added_on": now, "code_verifier": "v2"},
            }
        }
        prune_expired_verifiers(session, now=now + 100)
        self.assertNotIn("state-old", session["oidc_states"])
        self.assertIn("state-fresh", session["oidc_states"])

    def test_prune_expired_verifiers_handles_missing_states(self):
        from core.auth_pkce import prune_expired_verifiers
        session = {}
        prune_expired_verifiers(session)
        self.assertEqual(session, {})

    def test_prune_expired_verifiers_receives_list_quietly(self):
        from core.auth_pkce import prune_expired_verifiers
        session = {"oidc_states": ["not", "a", "dict"]}
        prune_expired_verifiers(session)
        self.assertEqual(session["oidc_states"], ["not", "a", "dict"])

    def test_oidc_init_view_returns_302_with_pkce_params(self):
        from unittest.mock import patch
        response = self.client.get(reverse("oidc_authentication_init"))
        self.assertEqual(response.status_code, 302)
        redirect_url = response["Location"]
        self.assertIn("code_challenge=", redirect_url)
        self.assertIn("code_challenge_method=S256", redirect_url)
        self.assertIn("state=", redirect_url)
        self.assertIn("nonce=", redirect_url)

    def test_oidc_init_view_sets_session_state(self):
        self.client.get(reverse("oidc_authentication_init"))
        session = self.client.session
        self.assertIn("oidc_states", session)
        self.assertIsInstance(session["oidc_states"], dict)
        self.assertGreater(len(session["oidc_states"]), 0)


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
