# iyou_ride (Codename: Fuber)
> Federated Utility-Based Economic Rides — Decentralized Peer-to-Peer Rideshare Engine

`iyou_ride` is an open-market, headless marketplace coordinator satellite application built for the Omni-Social framework. It eliminates corporate middleman overhead (0% corporate take-rate) by replacing proprietary matchmaking logic with transparent, distributed auctions utilizing the Nostr protocol and secure coordination channels via end-to-end encrypted XMPP multi-user chat rooms.

## Core Architectural Mandate
**"Postgres is for Indexing, not Ownership."** This application retains a strictly temporary footprint. The cloud-facing database indexes active hails and proposals solely for real-time regional discovery. The moment a trip transitions to `COMPLETED`, its lifecycle records are compiled into a deterministic JSON archive for offloading to the citizens' local enclaves (`iyou_home`) and permanently erased from the relational database cache.

## Local Workspace Telemetry
- **Framework**: Django 5.2+ (Scaffolded using `uv`)
- **Identity Backend**: Delegated OIDC via `iyou_idp` (`MyOIDCAuthenticationBackend`)
- **Crypto Engine**: BIP-340 Schnorr verification via `coincurve` (Python), `@noble/secp256k1` (Browser)
- **Real-Time Layer**: Zero-dependency Server-Sent Events (SSE)
- **Multitenancy Layer**: Dynamic Right-to-Left Host Parameter Middleware

## Local Verification Commands
```bash
# Execute environment configuration and settings path checks
uv run python manage.py check

# Run the full integration testing matrix
uv run python manage.py test core
```
