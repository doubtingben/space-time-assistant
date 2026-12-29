# Space-Time Assistant (STA)

A native mobile personal assistant backed by a locally hosted, containerized FastAPI + PostGIS server exposed securely through Cloudflare Tunnel (`cloudflared`).

STA actively tracks your geophysical location across multiple sources, consolidates commitments from Google Calendar, TickTick, and conversational chat, detects both time overlaps and space-time transit conflicts, tells you when to start moving, and surfaces untimed errands when you arrive at designated places.

## Repository Layout

- [`flake.nix`](flake.nix) — Nix flake dev shell & test/build apps (`test-backend`, `export-openapi`, `test-ios`)
- [`docker-compose.yml`](docker-compose.yml) — PostGIS + FastAPI backend + `cloudflared` tunnel sidecars
- [`backend/`](backend/) — Python 3.12 / FastAPI backend, Alembic PostGIS migrations, location fusion, space-time engine, Google Calendar & TickTick connectors, provider-agnostic STA agent, APNs dispatcher
- [`ios/`](ios/) — Native Swift 6 / SwiftUI iOS app (`SpaceTimeAssistant.xcodeproj` + optional `project.yml`)
- [`android/`](android/) — Planned native Kotlin / Jetpack Compose Android client
- [`shared/openapi.json`](shared/openapi.json) — Exported OpenAPI 3 schema shared across mobile clients
- [`docs/setup.md`](docs/setup.md) — Full setup guide (Nix, Docker, Cloudflare Tunnel, OAuth, Apple Developer & APNs)

## Quick Start

```bash
# 1. Configure environment
cp .env.example .env

# 2. Run backend lint & tests via Nix flake
nix --extra-experimental-features "nix-command flakes" run .#test-backend

# 3. Boot containerized backend + PostGIS (+ ephemeral HTTPS quick tunnel)
docker compose --profile quick-tunnel up --build

# 4. Run iOS Simulator tests via Nix flake and open in Xcode
nix --extra-experimental-features "nix-command flakes" run .#test-ios
open ios/SpaceTimeAssistant.xcodeproj
```

See [docs/setup.md](docs/setup.md) for persistent Cloudflare Tunnel, Google Calendar, TickTick, LLM provider, OwnTracks/Home Assistant location webhooks, and Apple Developer signing setup.
