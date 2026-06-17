# iyou_ride // Core Developer Architecture Reference Guide

## 1. Project Identity

| Field | Value |
| :--- | :--- |
| **Repository** | `iyou_ride` |
| **Ecosystem Status** | Relying Party Satellite (OIDC Session Anchored) |
| **Authentication Flow** | Session-anchored passwordless identity mapping via `sub` claim |
| **License** | AGPL-3.0 |
| **Core Intent** | Headless open auction data board for peer-to-peer vehicle hailing |

## 2. Technology Stack

| Component | Choice / Implementation Strategy |
| :--- | :--- |
| **Python Engine** | 3.13+ runtime environment managed via `uv` |
| **Web Framework** | Django 5.2 (DRF-free constraint enforced across endpoints) |
| **Crypto Layer** | `coincurve` utilizing BIP-340 Schnorr algorithms |
| **Real-Time Communication** | Native `StreamingHttpResponse` Server-Sent Events (SSE) |
| **Static Distribution** | WhiteNoise asset serving with compressed manifest stores |
| **Cookie Namespaces** | Isolated tracking boundaries (`rider_sessionid`, `rider_csrftoken`) |

## 3. Data Schema Matrix & Indexes

The relational storage schema operates exclusively as an ephemeral discovery board. Long-term archival persistence follows flat-file directories inside the local user enclaves.

### 3.1 `SovereignIdentityProfile` (OIDC Session Anchor)
- One-to-One with `auth.User`, maps the OIDC `sub` claim (DID) to a local user.
- Stores `nostr_public_key` for cryptographic marketplace identity and `is_verified_driver` compliance flag.

### 3.2 `RideRequest` (Active Ingest Queue)
- Indexed primarily on `status` and `geohash` strings via a composite index boundary.
- Stores the unmutated, raw incoming Nostr JSON block inside the `raw_event` container.

### 3.3 `RideBid` (Driver Auction Feed)
- Tied via Foreign Key constraint to the parent request structure.
- Enforces an exclusive unique target block combination rule: `unique_together = ('request', 'driver_pubkey', 'status')`.

### 3.4 `ActiveRideSession` (Trip State Coordinator)
- Tied via One-to-One constraints to the parent `RideRequest`.
- Maintains the transient `xmpp_room_jid` parameter required to establish encrypted client side coordination paths.

## 4. Inbound Protocol Specifications (Nostr Core)

Headless data exchange maps directly across defined asynchronous message envelopes:

### Kind 20260 (Ride Request Hail)
- Emitted by the rider node. Contains coarse `g` location geohash bounds tags and maximum limits:
  ```json
  "tags": [
    ["g", "dp3wm"],
    ["max_fare_sats", "25000"]
  ]
  ```

### Kind 20261 (Driver Proposal Bid)
- Emitted by the driver client targeting an open request event entity:
  ```json
  "tags": [
    ["e", "original_request_event_id_hex"],
    ["fare_sats", "21500"],
    ["estimated_pickup_minutes", "5"]
  ]
  ```

## 5. Browser-Based Signing (Developer HUD)

The local diagnostic dashboard (`/`) performs real BIP-340 Schnorr signing client-side using `@noble/secp256k1`. Pre-configured test key pairs:

| Role | Private Key | Public Key (x-only) |
| :--- | :--- | :--- |
| Rider | `0000...0001` | `79be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798` |
| Driver | `0000...0002` | `c6047f9441ed7d6d3045406e95c07cd85c778e4b8cef3ca7abac09b95c709ee5` |

The event ID is computed as SHA-256 of the NIP-01 canonical array `[0, pubkey, created_at, kind, tags, content]`, then signed via `nobleSecp256k1.schnorr.sign(eventId, privateKeyHex)`. The backend verifies with `coincurve.PublicKeyXOnly(pubkey_bytes).verify(sig_bytes, hash_bytes)`.

## 6. API Endpoint Inventory

All programmatic interface surfaces exchange structured, unified `{"valid": bool, ...}` response contracts.

| Method | Route Path | Component Handler Class | Operational Role |
| :--- | :--- | :--- | :--- |
| POST | `/api/nostr/ingest/` | `NostrIngestWebhookView` | Validates signatures, cast bounds, routes event types |
| GET | `/api/marketplace/` | `DriverMarketplaceFeedView` | Returns active, unmatched regional requests by geohash |
| GET | `/api/marketplace/stream/` | `MarketplaceEventStreamView` | Emits persistent Server-Sent Events push telemetry logs |
| GET | `/api/request/<id>/bids/` | `RiderBidSelectionView` | Evaluates contender proposal listings for riders |
| POST | `/api/request/<id>/accept/` | `RiderBidSelectionView` | Locks match states atomically using `select_for_update` |
| POST | `/api/session/<id>/step/` | `RideLifecycleTransitionView` | State-machine step mutations (pickup, complete) |
| POST | `/api/dev/purge/` | `DevLocalPurgeTriggerView` | Invokes server cache clearing (restricted via `DEBUG`) |

## 7. The Lifecycle State Machine

Trips flow down a deterministic, one-way transactional cascade rule:

```
[Kind 20260 Ingest] ──> REQUESTED
                           │
                 (Atomic Bid Acceptance Action)
                           ▼
                        MATCHED ──> [XMPP Multi-User Coordination Room Active]
                           │
             (Mutual Rider/Driver Pickup Confirmation)
                           ▼
                        ACTIVE
                           │
               (Destination Arrival Cleared)
                           ▼
                       COMPLETED ──> [Archive Compiled for Sync] ──> ∅ (Wiped from DB)
```
