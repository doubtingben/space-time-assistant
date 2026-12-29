# Space-Time Assistant (STA) — Setup & Deployment Guide

This guide walks through running STA locally in containers behind a Cloudflare Tunnel, connecting Google Calendar & TickTick, feeding additional location sources, and deploying the native iOS app to your iPhone.

> For a **production NixOS deployment on Proxmox** (with local PostgreSQL/PostGIS, SOPS secrets, permanent Cloudflare Tunnel, and full GCP + TickTick OAuth walkthrough), see [docs/production-deployment.md](production-deployment.md).

---

## 1. Nix Flake Setup

Your repo uses `flake.nix` for reproducible backend testing, OpenAPI schema export, and Xcode project generation.

To avoid passing `--extra-experimental-features` on every command, enable flakes permanently:

```bash
mkdir -p ~/.config/nix
echo "experimental-features = nix-command flakes" >> ~/.config/nix/nix.conf
```

Useful flake commands:

```bash
# Enter the development shell (Python 3.12, ruff, pytest, swiftformat, cloudflared, psql)
nix develop

# Lint + run backend test suite
nix run .#test-backend

# Regenerate shared/openapi.json from FastAPI
nix run .#export-openapi

# Build & run native iOS XCTest suite on iOS Simulator (macOS)
nix run .#test-ios
```

---

## 2. Containerized Backend & Cloudflare Tunnel

1. Copy the environment template and generate a strong personal API token:

   ```bash
   cp .env.example .env
   openssl rand -hex 32
   ```

   Set `STA_API_TOKEN` in `.env` to that generated secret.

### Option A: Zero-Config Quick Tunnel (Fastest for Initial Mobile Testing)

No Cloudflare domain or tunnel token needed:

```bash
docker compose --profile quick-tunnel up --build
```

Inspect the `cloudflared-quick` logs to grab the generated `https://*.trycloudflare.com` URL:

```bash
docker compose logs -f cloudflared-quick
```

### Option B: Persistent Named Cloudflare Tunnel (Recommended for Daily Use)

1. Open the **Cloudflare Zero Trust Dashboard → Networks → Tunnels → Create a tunnel**.
2. Choose **Cloudflared**, name it (e.g. `space-time-assistant`), and copy the connector token into `CLOUDFLARED_TOKEN` in `.env`.
3. Under **Public Hostname**, map your hostname (e.g. `sta.yourdomain.com`) to service `http://api:8000`.
4. Set `STA_PUBLIC_BASE_URL=https://sta.yourdomain.com` in `.env`.
5. Start the stack:

   ```bash
   docker compose --profile tunnel up -d --build
   ```

---

## 3. Configure LLM Provider (STA Agent Brain)

Edit `.env` to pick whichever provider you want:

| Provider | `STA_LLM_PROVIDER` | Example `STA_LLM_MODEL` | Notes |
|---|---|---|---|
| OpenAI | `openai` | `gpt-4o-mini` or `gpt-4.1` | Set `STA_LLM_API_KEY` |
| Anthropic | `anthropic` | `claude-sonnet-4-20250514` | Set `STA_LLM_API_KEY` |
| Google Gemini | `gemini` | `gemini-2.5-flash` | Set `STA_LLM_API_KEY` |
| Local Ollama | `ollama` | `qwen2.5:14b` or `llama3.1` | Set `STA_LLM_BASE_URL=http://host.docker.internal:11434/v1` |
| Built-in Mock | `mock` | *(unused)* | Zero-key offline fallback for testing |

---

## 4. Routing & Traffic-Aware ETA

By default, `STA_ROUTING_PROVIDER=heuristic` estimates travel times locally with zero API keys.
For live traffic driving/transit ETAs and automatic geocoding of calendar addresses:

1. Enable **Routes API** and **Geocoding API** in Google Cloud Console.
2. In `.env`, set:

   ```env
   STA_ROUTING_PROVIDER=google
   GOOGLE_MAPS_API_KEY=your-google-maps-key
   ```

---

## 5. Connecting Event Sources (Google Calendar & TickTick)

Make sure `STA_PUBLIC_BASE_URL` in `.env` matches your active HTTPS tunnel URL (e.g. `https://sta.yourdomain.com`).

### Google Calendar
1. In **Google Cloud Console → APIs & Services**, enable **Google Calendar API**.
2. Create an **OAuth 2.0 Client ID (Web Application)** with Authorized Redirect URI:
   ```
   https://sta.yourdomain.com/v1/integrations/google_calendar/callback
   ```
3. Add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` to `.env` and restart `api`.
4. In the iOS app **Settings → Event Sources**, tap **Connect** next to Google Calendar.

### TickTick
1. Register an app in the **TickTick Developer Center** (`https://developer.ticktick.com/manage`).
2. Set the OAuth Redirect URL to:
   ```
   https://sta.yourdomain.com/v1/integrations/ticktick/callback
   ```
3. Add `TICKTICK_CLIENT_ID` and `TICKTICK_CLIENT_SECRET` to `.env` and restart `api`.
4. In the iOS app **Settings → Event Sources**, tap **Connect** next to TickTick.
   - **Tip**: Untimed TickTick tasks tagged with a Place name or alias (e.g. `#grocery`, `#home`, `#hardware`) automatically become **space-only commitments** that alert you on arrival!

---

## 6. Adding More Location Sources (Multi-Source Fusion)

In addition to native iOS GPS + Significant Location Changes + Visits + Geofences + CoreMotion, STA accepts external location feeds:

- **OwnTracks (HTTP mode)**:
  - URL: `https://sta.yourdomain.com/v1/location/webhooks/owntracks?token=<STA_API_TOKEN>`
- **Home Assistant / iOS Shortcuts / Custom Webhook**:
  - `POST https://sta.yourdomain.com/v1/location/webhooks/generic`
  - Header: `Authorization: Bearer <STA_API_TOKEN>`
  - JSON body:
    ```json
    {
      "source": "home_assistant",
      "device_id": "iphone-ha",
      "latitude": 40.7420,
      "longitude": -73.9920,
      "accuracy_meters": 15.0,
      "wifi_ssid": "HomeWiFi"
    }
    ```

---

## 7. Building & Signing the Native iOS App on Your iPhone

1. Open the Xcode project (uses Xcode's folder-synchronized groups, so no generator step is needed):

   ```bash
   open ios/SpaceTimeAssistant.xcodeproj
   ```

2. In Xcode, select the **SpaceTimeAssistant** target → **Signing & Capabilities**:
   - Sign in with your Apple Developer account and select your **Team**.
   - Update **Bundle Identifier** (e.g. `com.<yourname>.spacetimeassistant`) if desired.
   - Click **+ Capability** and add:
     - **Push Notifications**
     - **Time Sensitive Notifications** (recommended for "Time to move" alerts)
     - Verify **Background Modes** has *Location updates*, *Background fetch*, and *Remote notifications* checked.
3. Connect your iPhone and press **Run (⌘R)**.
4. On first launch:
   - Open **Settings**, enter your `cloudflared` URL and `STA_API_TOKEN`, and tap **Save & Test Connection**.
   - Grant **Always** Location permission (iOS prompts "When In Use" first, then lets you upgrade to "Always") and **Notifications**.

### Optional: Remote APNs Push Setup (`.p8` Key)
Local notifications & on-device geofences work immediately. To enable server-initiated remote APNs pushes while the app is suspended:

1. In **Apple Developer Portal → Certificates, Identifiers & Profiles → Keys**, create a key with **Apple Push Notifications service (APNs)** enabled and download the `.p8` file.
2. Note the **Key ID** and your **Team ID**.
3. Mount the `.p8` file into the `api` container (e.g. `/run/secrets/apns_key.p8`) and set `APNS_KEY_ID`, `APNS_TEAM_ID`, `APNS_BUNDLE_ID`, and `APNS_AUTH_KEY_PATH` in `.env`.
