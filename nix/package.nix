{ lib
, pkgs
, python312
, backendSrc ? ../backend
}:

let
  pythonPackages = python312.pkgs;

  staPackage = pythonPackages.buildPythonPackage {
    pname = "space-time-assistant";
    version = "0.1.0";
    pyproject = true;

    src = lib.cleanSourceWith {
      src = backendSrc;
      filter = path: type:
        let
          baseName = baseNameOf (toString path);
        in
        !(lib.elem baseName [
          "__pycache__"
          ".pytest_cache"
          ".ruff_cache"
          ".venv"
          "sta_dev.db"
        ]) && !(lib.hasSuffix ".pyc" baseName);
    };

    build-system = with pythonPackages; [
      setuptools
    ];

    dependencies = with pythonPackages; [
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
    ];

    # nixpkgs versions may differ slightly from upstream optional extras names
    # (e.g. uvicorn[standard], httpx[http2], pyjwt[crypto]).
    dontCheckRuntimeDeps = true;
    doCheck = false;

    postInstall = ''
      mkdir -p $out/share/sta
      cp -r alembic $out/share/sta/alembic
      sed \
        -e "s|^script_location = .*|script_location = $out/share/sta/alembic|" \
        -e "/^prepend_sys_path = /d" \
        alembic.ini > $out/share/sta/alembic.ini
    '';

    meta = with lib; {
      description = "Space-Time Assistant (STA) FastAPI backend";
      license = licenses.mit;
      platforms = platforms.unix;
    };
  };

  pythonEnv = python312.withPackages (_: [ staPackage ]);

  staServer = pkgs.writeShellApplication {
    name = "sta-server";
    runtimeInputs = [ pythonEnv ];
    text = ''
      set -euo pipefail
      exec uvicorn sta.main:app \
        --host "''${STA_HOST:-127.0.0.1}" \
        --port "''${STA_PORT:-8000}" \
        --workers 1 \
        --proxy-headers \
        --forwarded-allow-ips="''${STA_FORWARDED_ALLOW_IPS:-127.0.0.1}" \
        "$@"
    '';
  };

  staMigrate = pkgs.writeShellApplication {
    name = "sta-migrate";
    runtimeInputs = [ pythonEnv ];
    text = ''
      set -euo pipefail
      if [ "$#" -eq 0 ]; then
        exec alembic -c "${staPackage}/share/sta/alembic.ini" upgrade head
      else
        exec alembic -c "${staPackage}/share/sta/alembic.ini" "$@"
      fi
    '';
  };
in
pkgs.symlinkJoin {
  name = "space-time-assistant-${staPackage.version}";
  paths = [
    staPackage
    staServer
    staMigrate
  ];
  passthru = {
    inherit pythonEnv staPackage;
  };
  meta = staPackage.meta // {
    mainProgram = "sta-server";
  };
}
