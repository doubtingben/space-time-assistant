# Space-Time Assistant (STA) — Production Deployment & OAuth Setup Guide

This guide covers standing up STA in production on a dedicated NixOS VM (`nixos-sta`) hosted on the Proxmox node defined in `/Users/bwilson/repos/framework-13`, fronted by a permanent named **Cloudflare Tunnel**, with **Google Calendar** (via a new GCP project) and **TickTick** OAuth2 configured.

---

## Architecture Overview

```text
iPhone App / OwnTracks / Google & TickTick OAuth Callbacks
  │
  ▼ HTTPS (TLS terminated at Cloudflare Edge)
Cloudflare Named Tunnel  (https://sta.<your-domain>)
  │
  ▼ cloudflared-sta.service (outbound QUIC/HTTP2 from VM, no open inbound ports)
127.0.0.1:8000 — space-time-assistant.service (single-worker uvicorn + scheduler)
  │
  ▼ Unix socket peer auth (/run/postgresql)
PostgreSQL 16 + PostGIS  (local DB `sta`, role `sta`)

Management Plane: Tailscale (SSH, nixos-rebuild, optional Ollama at http://nixos-gpt:11434/v1)
```

### What this repo provides for NixOS

`flake.nix` now exports:
- `packages.<system>.sta-backend` (also `packages.<system>.default`): builds the `sta` Python package plus two self-contained wrappers:
  - `sta-server`: runs `uvicorn sta.main:app` with `--workers 1` (required for the in-memory OAuth CSRF state cache and the in-process background scheduler) and `--proxy-headers`.
  - `sta-migrate`: runs `alembic upgrade head` using the packaged migrations in the Nix store.
- `nixosModules.default` (also `nixosModules.space-time-assistant`): defines `services.space-time-assistant.*`, which provisions:
  - System user/group `sta`
  - Local PostgreSQL 16 + PostGIS (`services.postgresql`) and `sta-postgres-init.service` (creates the `postgis` extension as `postgres` before migrations run)
  - Hardened `space-time-assistant.service` (automatically runs `sta-migrate` in `ExecStartPre`)
  - Optional hardened `cloudflared-sta.service` (loads the tunnel token via systemd `LoadCredential` into `TUNNEL_TOKEN` so it never appears on the command line)

---

## Prerequisites

Choose these values upfront — you will use them across Cloudflare, GCP, TickTick, and NixOS:

1. **Public hostname** on a Cloudflare-managed DNS zone, e.g.:
   ```text
   https://sta.yourdomain.com
   ```
   *(Replace `sta.yourdomain.com` everywhere below with your actual hostname.)*
2. **Personal STA API Bearer token**:
   ```bash
   openssl rand -hex 32
   ```
   Save this for `STA_API_TOKEN` in SOPS and for pairing your iPhone.

---

## Part 1: Permanent Cloudflare Tunnel

1. Open **Cloudflare Zero Trust Dashboard → Networks → Tunnels → Create a tunnel**.
2. Choose **Cloudflared**, name it `space-time-assistant` (or `nixos-sta`), and save.
3. On the **Install and run a connector** screen, copy the **connector token** (a long base64 string starting with `eyJ...`). Save this for `cloudflared_tunnel_token` in SOPS.
4. Go to the **Public Hostname** tab → **Add a public hostname**:
   - **Subdomain / Domain**: `sta` / `yourdomain.com` (producing `https://sta.yourdomain.com`)
   - **Service Type**: `HTTP`
   - **URL**: `127.0.0.1:8000`
5. Click **Save hostname**.

> [!WARNING]
> **Do not place a Cloudflare Access interactive login gate** in front of `sta.yourdomain.com`. Google/TickTick OAuth browser redirects (`/v1/integrations/*/callback`), iOS app requests, and OwnTracks webhooks must reach the backend directly. All `/v1/*` API endpoints are protected by `Authorization: Bearer <STA_API_TOKEN>`, and OAuth callbacks validate a server-side CSRF `state` token.

---

## Part 2: New GCP Project & Google Calendar OAuth2

### 2.1 Create the GCP Project

1. Open [Google Cloud Console](https://console.cloud.google.com/).
2. Click the project selector at the top → **New Project**.
3. Name it `space-time-assistant` (or similar), leave Organization/Location as desired, and click **Create**.
4. Switch the active project selector to the new project.

### 2.2 Enable Required (and Optional) APIs

Go to **APIs & Services → Library** and enable:
- **Google Calendar API** *(required for calendar sync)*
- **Routes API** *(optional — enables live traffic-aware driving/transit ETAs when `routingProvider = "google"`)*
- **Geocoding API** *(optional — enables geocoding calendar event street addresses when `routingProvider = "google"`)*

### 2.3 Configure Google Auth Platform (OAuth Consent Screen)

1. Go to **Google Auth Platform** (or **APIs & Services → OAuth consent screen**) → **Get Started**:
   - **App name**: `Space-Time Assistant`
   - **User support email**: your Google account email
   - **Audience**:
     - Choose **External** for a personal `@gmail.com` account.
     - Choose **Internal** only if you use a Google Workspace organization and only want accounts in that org to sign in.
   - **Contact Information**: your email address
   - Accept the policy and click **Create**.
2. Add the OAuth scope under **Google Auth Platform → Data Access → Add or Remove Scopes**:
   - Add `https://www.googleapis.com/auth/calendar.events`
   - Click **Update** → **Save**.
3. Configure **Audience → Test users & Publishing status**:
   - Under **Audience → Test users**, click **+ Add users** and add your Google account email.

> [!IMPORTANT]
> **Two common Google OAuth pitfalls for personal External apps:**
> 1. **`Error 403: access_denied`**: happens if Publishing status is **Testing** and your Google email is not listed under **Test users**.
> 2. **7-day refresh token expiration**: while Publishing status is **Testing** on an External app, Google forcibly expires refresh tokens after **7 days**. To avoid re-authenticating every week, go to **Google Auth Platform → Audience** and click **Publish App** (moving it to **In production**). You do **not** need to complete Google's app verification review for personal use: during your one-time sign-in, click **Advanced → Go to Space-Time Assistant (unsafe)** and grant Calendar access. Your refresh token will then stay valid long-term.

### 2.4 Create the OAuth 2.0 Client ID

1. Go to **Google Auth Platform → Clients** (or **APIs & Services → Credentials → + Create Credentials → OAuth client ID**).
2. Set:
   - **Application type**: `Web application`
   - **Name**: `STA Production`
   - **Authorized redirect URIs** → **+ Add URI**:
     ```text
     https://sta.yourdomain.com/v1/integrations/google_calendar/callback
     ```
     *(Must match `STA_PUBLIC_BASE_URL` + `/v1/integrations/google_calendar/callback` with no trailing slash mismatch.)*
3. Click **Create** and save:
   - **Client ID** → `GOOGLE_CLIENT_ID`
   - **Client Secret** → `GOOGLE_CLIENT_SECRET`

### 2.5 (Optional) Create a Google Maps Platform API Key

Skip this section if you want to stay on `routingProvider = "heuristic"` (zero-cost local estimates).

1. Ensure a billing account is linked to the GCP project (personal STA traffic stays well within Google Maps Platform's monthly free usage threshold).
2. Go to **APIs & Services → Credentials → + Create Credentials → API key**.
3. Open the newly created key → **API restrictions → Restrict key** → select only **Routes API** and **Geocoding API** → **Save**.
4. Save the key as `GOOGLE_MAPS_API_KEY`.

---

## Part 3: TickTick OAuth2

1. Open the [TickTick Developer Center](https://developer.ticktick.com/manage) and sign in with your TickTick account.
2. Click **+ App Name** to register a new app (e.g. `Space-Time Assistant`).
3. Click **Edit** on the new app and set **OAuth redirect URL** to:
   ```text
   https://sta.yourdomain.com/v1/integrations/ticktick/callback
   ```
4. Click **Save** and record:
   - **Client ID** → `TICKTICK_CLIENT_ID`
   - **Client Secret** → `TICKTICK_CLIENT_SECRET`

Notes:
- STA requests scopes `tasks:read tasks:write`.
- TickTick access tokens typically remain valid for ~180 days. When a token eventually expires, re-tap **Connect** next to TickTick in the iOS app.

---

## Part 4: NixOS Deployment on Proxmox (`/Users/bwilson/repos/framework-13`)

### 4.1 Push `space-time-assistant` to a Git Remote

Because `framework-13/flake.nix` pins application repos as flake inputs, commit and push `space-time-assistant` first (for example to GitHub or SourceHut):

```bash
cd /Users/bwilson/repos/space-time-assistant
git add -A
git commit -m "Initial commit with NixOS backend package and module"
git remote add origin <your-git-remote-url>
git push -u origin main
```

### 4.2 Add `space-time-assistant` Input & Host to `framework-13/flake.nix`

In `/Users/bwilson/repos/framework-13/flake.nix`:

1. Add the flake input under `inputs`:
   ```nix
   space-time-assistant = {
     url = "github:doubtingben/space-time-assistant"; # or git+https://git.sr.ht/~doubtingben/space-time-assistant
     inputs.nixpkgs.follows = "nixpkgs";
   };
   ```
2. Add `nixosConfigurations.nixos-sta` under `outputs`:
   ```nix
   nixosConfigurations.nixos-sta = nixpkgs.lib.nixosSystem {
     system = "x86_64-linux";
     specialArgs = { inherit inputs; };

     modules = [
       sops-nix.nixosModules.sops
       disko.nixosModules.disko
       home-manager.nixosModules.home-manager
       inputs.space-time-assistant.nixosModules.default

       ./hosts/common/default.nix
       ./hosts/nixos-sta/default.nix
       ./users/bwilson/nixos.nix

       {
         nixpkgs.config.allowUnfree = true;
         nixpkgs.overlays = overlays;

         home-manager.useGlobalPkgs = true;
         home-manager.useUserPackages = true;
         home-manager.extraSpecialArgs = { inherit inputs; };
       }
     ];
   };
   ```

### 4.3 Add the Proxmox VM Spec to `framework-13/proxmox/vms.nix`

VMIDs `250`–`254` are currently assigned (`nixos-builds`, `nixos-gpt`, `nixos-analyze-this`, `nixos-back-channel`, `home-assistant`), so use **VMID `255`** under `vms`:

```nix
nixos-sta = {
  vmid = 255;
  bios = "ovmf"; # UEFI + systemd-boot (matches nixos-analyze-this)
  cores = 2;
  memory = 4096;
  diskSize = 32;
};
```

### 4.4 Create `framework-13/hosts/nixos-sta/`

Copy `disko-config.nix` and `hardware-configuration.nix` from `hosts/nixos-analyze-this/`:

```bash
cd /Users/bwilson/repos/framework-13
mkdir -p hosts/nixos-sta
cp hosts/nixos-analyze-this/disko-config.nix hosts/nixos-sta/
cp hosts/nixos-analyze-this/hardware-configuration.nix hosts/nixos-sta/
```

Create `hosts/nixos-sta/default.nix`:

```nix
{ config, pkgs, ... }:

{
  imports = [
    ./hardware-configuration.nix
    ./disko-config.nix
  ];

  networking.hostName = "nixos-sta";

  # SOPS configuration (age key staged by `nix run .#provision -- bootstrap`)
  sops.defaultSopsFile = ./secrets.yaml;
  sops.defaultSopsFormat = "yaml";
  sops.age.keyFile = "/var/lib/sops-nix/key.txt";

  sops.secrets.tailscale_auth_key = { };
  sops.secrets.cloudflared_tunnel_token = {
    owner = "root";
    group = "root";
    mode = "0400";
    restartUnits = [ "cloudflared-sta.service" ];
  };
  sops.secrets.sta_env = {
    owner = "root";
    group = "root";
    mode = "0400";
    restartUnits = [ "space-time-assistant.service" ];
  };

  # Boot loader (OVMF / UEFI)
  boot.loader.systemd-boot.enable = true;
  boot.loader.systemd-boot.configurationLimit = 5;

  # Automatic garbage collection
  nix.gc = {
    automatic = true;
    dates = "weekly";
    options = "--delete-older-than 7d";
  };

  # Networking & Tailscale management plane
  networking.networkmanager.enable = true;
  services.tailscale.enable = true;
  services.tailscale.authKeyFile = config.sops.secrets.tailscale_auth_key.path;
  services.resolved.enable = true;

  # Space-Time Assistant backend + PostgreSQL 16/PostGIS + Cloudflare Tunnel
  services.space-time-assistant = {
    enable = true;
    publicBaseUrl = "https://sta.yourdomain.com";
    environmentFile = config.sops.secrets.sta_env.path;

    # Choose your LLM provider:
    # - Local Ollama on nixos-gpt over Tailscale (no API key needed):
    #     provider = "ollama"; model = "gemma4:31b"; baseUrl = "http://nixos-gpt:11434/v1";
    # - Or cloud provider ("gemini" | "openai" | "anthropic") with STA_LLM_API_KEY in sta_env:
    llm = {
      provider = "gemini";
      model = "gemini-2.5-flash";
    };

    # Set to "google" if you added GOOGLE_MAPS_API_KEY in sta_env
    routingProvider = "heuristic";

    cloudflared = {
      enable = true;
      tokenFile = config.sops.secrets.cloudflared_tunnel_token.path;
    };
  };

  # Proxmox guest agent & SSH
  services.qemuGuest.enable = true;
  services.openssh.openFirewall = true;

  environment.systemPackages = with pkgs; [
    curl
    jq
  ];

  system.stateVersion = "25.11";
}
```

### 4.5 Create the Host SOPS Age Key & Encrypt Secrets

1. Generate an age keypair for `nixos-sta`:
   ```bash
   mkdir -p ~/.config/sops/age
   age-keygen -o ~/.config/sops/age/nixos-sta.txt
   ```
   Copy the printed `age1...` public key.

2. Add `&nixos-sta` to `/Users/bwilson/repos/framework-13/.sops.yaml`:
   - Under `keys:`:
     ```yaml
     - &nixos-sta age1<public-key-from-above>
     ```
   - Add `*nixos-sta` to both the `^users/bwilson/secrets\.yaml$` rule and the `secrets\.yaml$` rule.

3. Re-encrypt existing shared secrets so `nixos-sta` can decrypt `users/bwilson/secrets.yaml`:
   ```bash
   cd /Users/bwilson/repos/framework-13
   for f in $(git ls-files '*secrets.yaml'); do sops updatekeys -y "$f"; done
   ```

4. Create and edit `hosts/nixos-sta/secrets.yaml`:
   ```bash
   sops hosts/nixos-sta/secrets.yaml
   ```
   Populate it with:
   ```yaml
   tailscale_auth_key: tskey-auth-...
   cloudflared_tunnel_token: eyJhIjoi...
   sta_env: |
     STA_API_TOKEN=<64-hex-char-token>
     GOOGLE_CLIENT_ID=<your-gcp-client-id>.apps.googleusercontent.com
     GOOGLE_CLIENT_SECRET=<your-gcp-client-secret>
     TICKTICK_CLIENT_ID=<your-ticktick-client-id>
     TICKTICK_CLIENT_SECRET=<your-ticktick-client-secret>
     STA_LLM_API_KEY=<your-gemini-openai-or-anthropic-key>
     GOOGLE_MAPS_API_KEY=
   ```
   *(Leave `STA_LLM_API_KEY=` blank if using `ollama` on `nixos-gpt`. Add `APNS_KEY_ID` and `APNS_TEAM_ID` here if you also configure APNs `.p8` push.)*

### 4.6 Build-Check & Provision the VM on Proxmox

From `/Users/bwilson/repos/framework-13`:

```bash
# 1. Stage new files so the Nix flake sees them and update the lockfile
git add hosts/nixos-sta .sops.yaml proxmox/vms.nix flake.nix
nix flake update space-time-assistant

# 2. Verify the NixOS system evaluates and builds cleanly (run on an x86_64-linux builder or nixos-builds)
nix build .#nixosConfigurations.nixos-sta.config.system.build.toplevel

# 3. Preview the Proxmox VM creation plan
nix run .#provision -- plan nixos-sta

# 4. Build the bootstrap installer ISO (skip if already built and uploaded on pve)
nix build .#bootstrap-iso

# 5. Create VM 255, attach the installer ISO, boot, and print the nixos-anywhere command
#    Because ~/.config/sops/age/nixos-sta.txt exists, the printed command automatically
#    stages /var/lib/sops-nix/key.txt via --extra-files!
nix run .#provision -- bootstrap nixos-sta

# 6. Run the exact `nix run github:nix-community/nixos-anywhere -- ...` command printed above.

# 7. After the VM reboots into NixOS, detach the installer ISO and apply steady-state VM config:
nix run .#provision -- apply nixos-sta
```

---

## Part 5: Verification, iOS Pairing, and Connecting OAuth

### 5.1 Verify Backend, Database & Tunnel

SSH into `nixos-sta` (over Tailscale or LAN):

```bash
ssh root@nixos-sta
```

Check systemd units and health endpoints:

```bash
systemctl status postgresql sta-postgres-init space-time-assistant cloudflared-sta
curl -fsS http://127.0.0.1:8000/health
```

Then from your Mac or phone, verify the public Cloudflare Tunnel endpoint:

```bash
curl -fsS https://sta.yourdomain.com/health
# Expected: {"status":"ok","service":"space-time-assistant"}
```

Confirm OAuth providers show `configured: true`:

```bash
curl -fsS -H "Authorization: Bearer <STA_API_TOKEN>" \
  https://sta.yourdomain.com/v1/integrations/status | jq
```

You should see both `google_calendar` and `ticktick` with `"configured": true` and a populated `"auth_url"`.

### 5.2 Pair the iOS App

Either enter `https://sta.yourdomain.com` and `<STA_API_TOKEN>` manually in the iOS app's **Settings** tab, or generate a pairing QR code from this repo:

```bash
python3 scripts/pair-ios.py --url https://sta.yourdomain.com --token "<STA_API_TOKEN>"
```

### 5.3 Complete Google Calendar & TickTick OAuth

1. In the iOS app, open **Settings → Event Sources**.
2. Tap **Connect** next to **Google Calendar**:
   - Sign in with your Google account.
   - If you published the app to Production without Google verification, click **Advanced → Go to Space-Time Assistant (unsafe)** and grant Calendar access.
   - Google redirects to `https://sta.yourdomain.com/v1/integrations/google_calendar/callback`, exchanges the code, triggers an initial 30-day sync, and redirects back to `sta://oauth-complete?provider=google_calendar`.
3. Tap **Connect** next to **TickTick** and approve `tasks:read` / `tasks:write`.
4. Verify both providers are connected and syncing:
   ```bash
   curl -fsS -H "Authorization: Bearer <STA_API_TOKEN>" \
     https://sta.yourdomain.com/v1/integrations/status | jq
   ```
   You can also trigger a manual sync at any time:
   ```bash
   curl -fsS -X POST -H "Authorization: Bearer <STA_API_TOKEN>" \
     https://sta.yourdomain.com/v1/integrations/google_calendar/sync | jq
   curl -fsS -X POST -H "Authorization: Bearer <STA_API_TOKEN>" \
     https://sta.yourdomain.com/v1/integrations/ticktick/sync | jq
   ```

---

## Part 6: Day-2 Operations & Troubleshooting

### Deploying Backend Updates

After pushing commits to `space-time-assistant`:

```bash
cd /Users/bwilson/repos/framework-13
nix flake update space-time-assistant
nixos-rebuild switch --flake .#nixos-sta --target-host root@nixos-sta
```

`space-time-assistant.service` automatically runs `sta-migrate` (`alembic upgrade head`) on restart before starting `uvicorn`.

### Updating Secrets

```bash
cd /Users/bwilson/repos/framework-13
sops hosts/nixos-sta/secrets.yaml
nixos-rebuild switch --flake .#nixos-sta --target-host root@nixos-sta
```

`sops-nix` automatically restarts `space-time-assistant.service` or `cloudflared-sta.service` when their respective secrets change.

### Viewing Logs

```bash
ssh root@nixos-sta journalctl -u space-time-assistant -u cloudflared-sta -f
```

### PostgreSQL Backups

```bash
ssh root@nixos-sta sudo -u postgres pg_dump -Fc sta > sta-backup-$(date +%Y%m%d).dump
```

### Troubleshooting Checklist

| Symptom | Cause & Fix |
|---|---|
| Google OAuth `Error 400: redirect_uri_mismatch` | `services.space-time-assistant.publicBaseUrl` must exactly match the Authorized Redirect URI prefix in GCP (scheme + host, no trailing path). |
| Google OAuth `Error 403: access_denied` | GCP app is in **Testing** mode and your Google email is not in **Test users**. Add your email or publish the app. |
| Google Calendar stops syncing after 7 days | GCP External app is still in **Testing** mode (refresh tokens expire in 7 days). Move Audience to **In production** and reconnect once. |
| `400 Invalid or expired OAuth state` | The backend restarted between opening the auth URL and completing login, or an old `auth_url` was reused. Refresh `/v1/integrations/status` (or reload Settings) and tap **Connect** again. |
| `alembic` fails with PostGIS permission error | Check `systemctl status sta-postgres-init`; it must run as `postgres` before `space-time-assistant.service` to install the `postgis` extension. |
| Cloudflare Tunnel `502 Bad Gateway` | Confirm `space-time-assistant.service` is listening on `127.0.0.1:8000` and the Cloudflare Public Hostname targets `http://127.0.0.1:8000` (not `https://` or `api:8000`). |
