# Tesseract Central dev helper (Windows + Docker Desktop). Synthetic data only.
#   ./tc.ps1 up | down | bootstrap | migrate | test | seed | serve | build-frontend | shell
param([Parameter(Mandatory = $true)][string]$Command)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$env:MSYS_NO_PATHCONV = '1'
function Bench([string]$cmd) {
    docker compose -f "$here/docker-compose.yml" exec bench bash -lc "cd /home/frappe/bench-vol/frappe-bench && nvm use 22 >/dev/null && $cmd"
}
switch ($Command) {
    'up' { docker compose -f "$here/docker-compose.yml" up -d }
    'down' { docker compose -f "$here/docker-compose.yml" down }
    'bootstrap' {
        # one-time: bench (Frappe pinned in ADR-001), app link, dev + test sites
        docker compose -f "$here/docker-compose.yml" up -d
        docker compose -f "$here/docker-compose.yml" exec -u root bench chown frappe:frappe /home/frappe/bench-vol
        docker compose -f "$here/docker-compose.yml" exec bench bash -lc 'cd /home/frappe/bench-vol && export PYENV_VERSION=3.12 && nvm use 22 >/dev/null && bench init --skip-redis-config-generation --frappe-branch v15.128.0 --python "$(pyenv which python)" frappe-bench'
        Bench 'echo frappe > sites/apps.txt; bench set-config -g db_host mariadb; bench set-config -g redis_cache redis://redis-cache:6379; bench set-config -g redis_queue redis://redis-queue:6379; bench set-config -g redis_socketio redis://redis-socketio:6379; bench set-config -g allow_tests true'
        Bench 'ln -sfn /workspace/apps/tesseract_central apps/tesseract_central && uv pip install -e apps/tesseract_central --python ./env/bin/python && echo tesseract_central >> sites/apps.txt'
        foreach ($site in 'tc.localhost', 'test.localhost') {
            Bench "bench new-site $site --db-host mariadb --mariadb-root-password `"`$TC_DB_ROOT_PASSWORD`" --admin-password `"`$TC_ADMIN_PASSWORD`" --mariadb-user-host-login-scope='%' --install-app tesseract_central"
        }
        Bench 'ln -sfn /workspace/apps/tesseract_central/tesseract_central/public sites/assets/tesseract_central'
    }
    'migrate' { Bench 'bench --site tc.localhost migrate; bench --site test.localhost migrate' }
    'test' { Bench 'bench --site test.localhost run-tests --app tesseract_central' }
    'seed' { Bench 'bench --site tc.localhost execute tesseract_central.seed.synthetic.seed_dev' }
    'serve' { Bench '(pgrep -f apps/frappe/socketio.js >/dev/null || nohup node apps/frappe/socketio.js > /home/frappe/socketio.log 2>&1 &); bench use tc.localhost; bench serve --port 8000' }  # realtime on :9000 keeps Desk from polling a missing socket
    'build-frontend' { Push-Location "$here/../../frontend"; npm install; npm run build; Pop-Location }
    'shell' { docker compose -f "$here/docker-compose.yml" exec bench bash }
    default { throw "unknown command $Command" }
}
