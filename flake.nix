{
  description = "Space-Time Assistant (STA) — Nix flake for build, dev, lint, and test tooling";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    let
      nixosModule = import ./nix/module.nix self;
    in
    {
      nixosModules = {
        default = nixosModule;
        space-time-assistant = nixosModule;
      };
    }
    // flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs { inherit system; };
        isDarwin = pkgs.stdenv.isDarwin;

        staBackend = pkgs.callPackage ./nix/package.nix { };

        pythonEnv = pkgs.python312.withPackages (ps: with ps; [
          fastapi
          uvicorn
          pydantic
          pydantic-settings
          sqlalchemy
          alembic
          asyncpg
          aiosqlite
          httpx
          h2
          pyjwt
          cryptography
          pytest
          pytest-asyncio
          pytest-cov
          ruff
        ]);

        commonPackages = (with pkgs; [
          pythonEnv
          uv
          ruff
          cloudflared
          jq
          postgresql_16
        ]) ++ pkgs.lib.optionals isDarwin [
          pkgs.swiftformat
        ];

        backendTestApp = pkgs.writeShellApplication {
          name = "sta-test-backend";
          runtimeInputs = [ pythonEnv pkgs.ruff ];
          text = ''
            set -euo pipefail
            cd backend
            ruff check src tests
            pytest -v
          '';
        };

        exportOpenapiApp = pkgs.writeShellApplication {
          name = "sta-export-openapi";
          runtimeInputs = [ pythonEnv ];
          text = ''
            set -euo pipefail
            mkdir -p shared
            PYTHONPATH=backend/src python -m sta.scripts.export_openapi > shared/openapi.json
            echo "Exported shared/openapi.json"
          '';
        };

        iosBuildApp = pkgs.writeShellApplication {
          name = "sta-build-ios";
          text = ''
            set -euo pipefail
            if [ "$(uname -s)" != "Darwin" ]; then
              echo "iOS build requires macOS with Xcode installed." >&2
              exit 1
            fi
            /usr/bin/xcodebuild \
              -project ios/SpaceTimeAssistant.xcodeproj \
              -target SpaceTimeAssistantTests \
              -sdk iphonesimulator \
              ARCHS=arm64 \
              CODE_SIGNING_ALLOWED=NO \
              build
          '';
        };

        iosTestApp = pkgs.writeShellApplication {
          name = "sta-test-ios";
          text = ''
            set -euo pipefail
            if [ "$(uname -s)" != "Darwin" ]; then
              echo "iOS simulator tests require macOS with Xcode installed." >&2
              exit 1
            fi
            SIM_NAME="''${STA_IOS_SIMULATOR:-iPhone 17 Pro}"
            /usr/bin/xcodebuild \
              -project ios/SpaceTimeAssistant.xcodeproj \
              -scheme SpaceTimeAssistant \
              -destination "platform=iOS Simulator,name=$SIM_NAME" \
              CODE_SIGNING_ALLOWED=NO \
              test
          '';
        };
      in
      {
        devShells.default = pkgs.mkShell {
          name = "space-time-assistant";
          packages = commonPackages;

          PYTHONPATH = "backend/src";

          shellHook = ''
            echo "Space-Time Assistant (STA) dev shell ready."
            echo "  Python: $(python --version)"
            echo "  Tools:  ruff, pytest, uv, cloudflared${if isDarwin then ", swiftformat" else ""}"
            echo "  Apps:   nix run .#test-backend | .#export-openapi | .#build-ios | .#test-ios"
          '';
        };

        packages = {
          default = staBackend;
          sta-backend = staBackend;
        };

        apps = {
          sta-server = {
            type = "app";
            program = "${staBackend}/bin/sta-server";
          };
          sta-migrate = {
            type = "app";
            program = "${staBackend}/bin/sta-migrate";
          };
          test-backend = {
            type = "app";
            program = "${backendTestApp}/bin/sta-test-backend";
          };
          export-openapi = {
            type = "app";
            program = "${exportOpenapiApp}/bin/sta-export-openapi";
          };
          build-ios = {
            type = "app";
            program = "${iosBuildApp}/bin/sta-build-ios";
          };
          test-ios = {
            type = "app";
            program = "${iosTestApp}/bin/sta-test-ios";
          };
        };

        formatter = pkgs.nixpkgs-fmt;
      });
}
