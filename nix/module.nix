self:
{ config, lib, pkgs, ... }:

let
  cfg = config.services.space-time-assistant;

  defaultPackage =
    if self ? packages && self.packages ? ${pkgs.stdenv.hostPlatform.system} && self.packages.${pkgs.stdenv.hostPlatform.system} ? sta-backend
    then self.packages.${pkgs.stdenv.hostPlatform.system}.sta-backend
    else pkgs.callPackage ./package.nix { };

  effectiveDatabaseUrl =
    if cfg.databaseUrl != null then
      cfg.databaseUrl
    else if cfg.postgres.createLocally then
      "postgresql+asyncpg://${cfg.postgres.user}@/${cfg.postgres.database}?host=/run/postgresql"
    else
      "sqlite+aiosqlite:////var/lib/space-time-assistant/sta.db";

  baseEnv =
    {
      STA_ENV = cfg.env;
      STA_HOST = cfg.host;
      STA_PORT = toString cfg.port;
      STA_PUBLIC_BASE_URL = cfg.publicBaseUrl;
      STA_DATABASE_URL = effectiveDatabaseUrl;
      STA_LLM_PROVIDER = cfg.llm.provider;
      STA_LLM_MODEL = cfg.llm.model;
      STA_LLM_BASE_URL = cfg.llm.baseUrl;
      STA_ROUTING_PROVIDER = cfg.routingProvider;
      STA_ENABLE_WORKERS = lib.boolToString cfg.workers.enable;
      STA_DEPARTURE_CHECK_INTERVAL_SECONDS = toString cfg.workers.departureCheckIntervalSeconds;
      STA_SOURCE_SYNC_INTERVAL_SECONDS = toString cfg.workers.sourceSyncIntervalSeconds;
      STA_DEFAULT_PREP_BUFFER_MINUTES = toString cfg.workers.defaultPrepBufferMinutes;
      STA_ARRIVAL_COOLDOWN_MINUTES = toString cfg.workers.arrivalCooldownMinutes;
      APNS_BUNDLE_ID = cfg.apns.bundleId;
      APNS_USE_SANDBOX = lib.boolToString cfg.apns.useSandbox;
    }
    // lib.optionalAttrs (cfg.apns.authKeyFile != null) {
      APNS_AUTH_KEY_PATH = toString cfg.apns.authKeyFile;
    }
    // cfg.extraEnvironment;
in
{
  options.services.space-time-assistant = {
    enable = lib.mkEnableOption "Space-Time Assistant (STA) backend service";

    package = lib.mkOption {
      type = lib.types.package;
      default = defaultPackage;
      defaultText = lib.literalExpression "inputs.space-time-assistant.packages.\${pkgs.stdenv.hostPlatform.system}.sta-backend";
      description = "The Space-Time Assistant backend package providing sta-server and sta-migrate.";
    };

    user = lib.mkOption {
      type = lib.types.str;
      default = "sta";
      description = "System user account under which the STA backend runs.";
    };

    group = lib.mkOption {
      type = lib.types.str;
      default = "sta";
      description = "System group under which the STA backend runs.";
    };

    env = lib.mkOption {
      type = lib.types.str;
      default = "production";
      description = "STA_ENV value.";
    };

    host = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = "Bind address for uvicorn. Keep 127.0.0.1 when fronted by cloudflared.";
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8000;
      description = "TCP port for the STA FastAPI backend.";
    };

    openFirewall = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = "Open the STA backend TCP port in the NixOS firewall.";
    };

    publicBaseUrl = lib.mkOption {
      type = lib.types.str;
      default = "http://127.0.0.1:8000";
      example = "https://sta.example.com";
      description = "Public HTTPS base URL exposed by Cloudflare Tunnel (used for OAuth redirect URIs).";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "/run/secrets/sta_env";
      description = ''
        Path to an EnvironmentFile containing secrets such as STA_API_TOKEN,
        GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, TICKTICK_CLIENT_ID,
        TICKTICK_CLIENT_SECRET, STA_LLM_API_KEY, and GOOGLE_MAPS_API_KEY.
        Typically provided by sops-nix (`config.sops.secrets.sta_env.path`).
      '';
    };

    databaseUrl = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description = ''
        Override STA_DATABASE_URL. When null and postgres.createLocally is true,
        connects to the local PostgreSQL instance over Unix domain socket peer auth.
      '';
    };

    postgres = {
      createLocally = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Provision a local PostgreSQL 16 + PostGIS database for STA.";
      };

      package = lib.mkOption {
        type = lib.types.package;
        default = pkgs.postgresql_16;
        defaultText = lib.literalExpression "pkgs.postgresql_16";
        description = "PostgreSQL package to use when postgres.createLocally is enabled.";
      };

      database = lib.mkOption {
        type = lib.types.str;
        default = "sta";
        description = "PostgreSQL database name.";
      };

      user = lib.mkOption {
        type = lib.types.str;
        default = "sta";
        description = "PostgreSQL role name (must match services.space-time-assistant.user for peer auth).";
      };
    };

    llm = {
      provider = lib.mkOption {
        type = lib.types.enum [ "openai" "anthropic" "gemini" "ollama" "mock" ];
        default = "mock";
        description = "LLM provider for the STA conversational agent.";
      };

      model = lib.mkOption {
        type = lib.types.str;
        default = "gpt-4o-mini";
        description = "Model identifier for the configured LLM provider.";
      };

      baseUrl = lib.mkOption {
        type = lib.types.str;
        default = "";
        example = "http://nixos-gpt:11434/v1";
        description = "Optional OpenAI-compatible base URL (useful for Ollama on the tailnet).";
      };
    };

    routingProvider = lib.mkOption {
      type = lib.types.enum [ "heuristic" "google" ];
      default = "heuristic";
      description = "Travel-time and geocoding provider (set GOOGLE_MAPS_API_KEY in environmentFile for google).";
    };

    apns = {
      bundleId = lib.mkOption {
        type = lib.types.str;
        default = "com.spacetimeassistant.app";
        description = "iOS bundle identifier for APNs push notifications.";
      };

      authKeyFile = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "/run/secrets/apns_key_p8";
        description = "Optional path to Apple APNs .p8 private key file (readable by the STA service user).";
      };

      useSandbox = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Use APNs sandbox endpoint (true for Xcode debug builds, false for Release/TestFlight).";
      };
    };

    workers = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Run background departure-alert and calendar/TickTick sync loops.";
      };

      departureCheckIntervalSeconds = lib.mkOption {
        type = lib.types.int;
        default = 60;
        description = "Seconds between background departure-alert evaluations.";
      };

      sourceSyncIntervalSeconds = lib.mkOption {
        type = lib.types.int;
        default = 300;
        description = "Seconds between Google Calendar and TickTick background syncs.";
      };

      defaultPrepBufferMinutes = lib.mkOption {
        type = lib.types.int;
        default = 10;
        description = "Default preparation buffer before departure (minutes).";
      };

      arrivalCooldownMinutes = lib.mkOption {
        type = lib.types.int;
        default = 60;
        description = "Minimum cooldown between repeated arrival alerts for the same place (minutes).";
      };
    };

    cloudflared = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = false;
        description = "Run a permanent named Cloudflare Tunnel targeting the STA backend.";
      };

      tokenFile = lib.mkOption {
        type = lib.types.nullOr lib.types.str;
        default = null;
        example = "/run/secrets/cloudflared_tunnel_token";
        description = "Path to file containing the Cloudflare Tunnel connector token (typically from sops-nix).";
      };

      package = lib.mkOption {
        type = lib.types.package;
        default = pkgs.cloudflared;
        defaultText = lib.literalExpression "pkgs.cloudflared";
        description = "cloudflared package to use for the tunnel service.";
      };
    };

    extraEnvironment = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      description = "Extra non-secret environment variables passed to the STA backend.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = !(cfg.postgres.createLocally && cfg.databaseUrl == null) || (cfg.user == cfg.postgres.user);
        message = "services.space-time-assistant: user and postgres.user must match for local PostgreSQL peer auth (or set databaseUrl explicitly).";
      }
      {
        assertion = !cfg.cloudflared.enable || (cfg.cloudflared.tokenFile != null);
        message = "services.space-time-assistant.cloudflared.tokenFile must be set when cloudflared.enable is true.";
      }
    ];

    users.groups.${cfg.group} = { };
    users.users.${cfg.user} = {
      isSystemUser = true;
      group = cfg.group;
      description = "Space-Time Assistant backend service user";
    };

    networking.firewall.allowedTCPPorts = lib.mkIf cfg.openFirewall [ cfg.port ];

    services.postgresql = lib.mkIf cfg.postgres.createLocally {
      enable = true;
      package = cfg.postgres.package;
      extensions = ps: with ps; [ postgis ];
      ensureDatabases = [ cfg.postgres.database ];
      ensureUsers = [
        {
          name = cfg.postgres.user;
          ensureDBOwnership = true;
        }
      ];
    };

    # Alembic migration 0001 runs `CREATE EXTENSION IF NOT EXISTS postgis` and
    # creates PostGIS GiST indexes. Pre-create the extension as the postgres
    # superuser so the unprivileged `sta` role can run migrations cleanly.
    systemd.services.sta-postgres-init = lib.mkIf cfg.postgres.createLocally {
      description = "Enable PostGIS extension in Space-Time Assistant database";
      wantedBy = [ "multi-user.target" ];
      after = [ "postgresql.service" ];
      requires = [ "postgresql.service" ];
      before = [ "space-time-assistant.service" ];
      serviceConfig = {
        Type = "oneshot";
        User = "postgres";
        RemainAfterExit = true;
      };
      script = ''
        ${config.services.postgresql.package}/bin/psql -v ON_ERROR_STOP=1 \
          -d ${lib.escapeShellArg cfg.postgres.database} \
          -c "CREATE EXTENSION IF NOT EXISTS postgis;"
      '';
    };

    systemd.services.space-time-assistant = {
      description = "Space-Time Assistant (STA) Backend API";
      wantedBy = [ "multi-user.target" ];
      after = [ "network-online.target" ]
        ++ lib.optionals cfg.postgres.createLocally [
          "postgresql.service"
          "sta-postgres-init.service"
        ];
      wants = [ "network-online.target" ];
      requires = lib.optionals cfg.postgres.createLocally [
        "postgresql.service"
        "sta-postgres-init.service"
      ];
      environment = baseEnv;

      serviceConfig = {
        Type = "simple";
        User = cfg.user;
        Group = cfg.group;
        StateDirectory = "space-time-assistant";
        StateDirectoryMode = "0750";
        WorkingDirectory = "/var/lib/space-time-assistant";
        ExecStartPre = "${cfg.package}/bin/sta-migrate";
        ExecStart = "${cfg.package}/bin/sta-server";
        Restart = "always";
        RestartSec = "5s";

        # Systemd hardening
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictSUIDSGID = true;
        LockPersonality = true;
      } // lib.optionalAttrs (cfg.environmentFile != null) {
        EnvironmentFile = cfg.environmentFile;
      };
    };

    systemd.services.cloudflared-sta = lib.mkIf cfg.cloudflared.enable {
      description = "Cloudflare Tunnel for Space-Time Assistant";
      wantedBy = [ "multi-user.target" ];
      after = [ "network-online.target" "space-time-assistant.service" ];
      wants = [ "network-online.target" "space-time-assistant.service" ];

      serviceConfig = {
        Type = "simple";
        DynamicUser = true;
        LoadCredential = "tunnel-token:${toString cfg.cloudflared.tokenFile}";
        Restart = "always";
        RestartSec = "5s";

        # Systemd hardening
        NoNewPrivileges = true;
        PrivateTmp = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictSUIDSGID = true;
        LockPersonality = true;
      };

      script = ''
        export TUNNEL_TOKEN
        TUNNEL_TOKEN="$(${pkgs.coreutils}/bin/tr -d '\r\n' < "$CREDENTIALS_DIRECTORY/tunnel-token")"
        exec ${cfg.cloudflared.package}/bin/cloudflared tunnel --no-autoupdate run
      '';
    };
  };
}
