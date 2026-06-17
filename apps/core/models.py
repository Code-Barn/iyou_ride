from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


class RideRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = 'REQUESTED', 'Requested (Auction Open)'
        MATCHED = 'MATCHED', 'Matched (Coordination Active)'
        ACTIVE = 'ACTIVE', 'In-Transit'
        COMPLETED = 'COMPLETED', 'Completed and Purged'
        CANCELLED = 'CANCELLED', 'Cancelled'

    nostr_event_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True,
        help_text="The unique SHA-256 hex string of the signed Nostr event."
    )
    rider_pubkey = models.CharField(
        max_length=64,
        db_index=True,
        help_text="The rider's secp256k1 public key hex string."
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ride_requests"
    )
    geohash = models.CharField(
        max_length=12,
        db_index=True,
        help_text="Coarse geohash (e.g. 5-character resolution) used for regional driver matching."
    )
    max_fare_sats = models.PositiveIntegerField(
        help_text="Maximum price the rider is willing to pay for this journey in Satoshis."
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.REQUESTED,
        db_index=True
    )
    raw_event = models.JSONField(
        default=dict,
        blank=True,
        help_text="Full, un-mutated canonical JSON event wrapper containing signatures and tags."
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'geohash']),
        ]

    def __str__(self):
        return f"RideRequest [{self.status}] - Zone: {self.geohash} (Rider: {self.rider_pubkey[:8]})"


class RideBid(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending Decision'
        ACCEPTED = 'ACCEPTED', 'Bid Won'
        REJECTED = 'REJECTED', 'Bid Declined'
        EXPIRED = 'EXPIRED', 'Offer Expired'

    nostr_event_id = models.CharField(
        max_length=64,
        unique=True,
        db_index=True
    )
    request = models.ForeignKey(
        RideRequest,
        on_delete=models.CASCADE,
        related_name="bids"
    )
    driver_pubkey = models.CharField(
        max_length=64,
        db_index=True,
        help_text="The driver's secp256k1 public key hex string."
    )
    fare_sats = models.PositiveIntegerField(
        help_text="The definitive price proposal by the driver in Satoshis."
    )
    estimated_pickup_minutes = models.PositiveSmallIntegerField(
        help_text="Driver estimated arrival time boundary."
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True
    )
    raw_event = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['fare_sats', 'created_at']
        unique_together = ('request', 'driver_pubkey', 'status')

    def __str__(self):
        return f"Bid by {self.driver_pubkey[:8]} -> Request {self.request_id}: {self.fare_sats} sats"


class ActiveRideSession(models.Model):
    request = models.OneToOneField(
        RideRequest,
        on_delete=models.CASCADE,
        related_name="active_session"
    )
    winning_bid = models.ForeignKey(
        RideBid,
        on_delete=models.PROTECT,
        related_name="sessions"
    )
    xmpp_room_jid = models.CharField(
        max_length=255,
        help_text="Temporary multi-user OMEMO encrypted XMPP chatroom JID for coordinate exchange."
    )
    rider_confirmed_pickup = models.BooleanField(default=False)
    driver_confirmed_pickup = models.BooleanField(default=False)
    matched_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Active Session: Rider {self.request.rider_pubkey[:8]} <-> Driver {self.winning_bid.driver_pubkey[:8]}"


class SovereignIdentityProfile(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="identity_profile"
    )
    decentralized_identifier = models.CharField(
        max_length=255,
        unique=True,
        db_index=True,
        help_text="The citizen's canonical did:key or did:web root claim string."
    )
    nostr_public_key = models.CharField(
        max_length=64,
        unique=True,
        blank=True,
        null=True,
        db_index=True,
        help_text="The corresponding secp256k1 public key used for signing marketplace auctions."
    )
    is_verified_driver = models.BooleanField(
        default=False,
        help_text="True if the citizen has local verified credentials proving driver compliance status."
    )

    def __str__(self):
        return f"Identity Profile ({self.decentralized_identifier[:16]}...)"
