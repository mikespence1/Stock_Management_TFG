#!/usr/bin/env bash
set -euo pipefail

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$root"
env_file=.env.deploy
project=thrift-for-good
compose=(docker compose --env-file "$env_file" --project-name "$project")

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail "Run with sudo: sudo bash scripts/deploy-ubuntu.sh"
[[ -f /etc/os-release ]] || fail "This installer requires Ubuntu with systemd."
. /etc/os-release
[[ ${ID:-} == ubuntu && -d /run/systemd/system ]] || fail "This installer requires Ubuntu with systemd."
case "$root" in *'"'*|*'\'*|*'%'*|*$'\n'*) fail "Extract the application to a directory without quotes, backslashes, percent signs, or line breaks.";; esac

# The managed deployment configuration is the source of truth.
unset POSTGRES_PASSWORD PII_POSTGRES_PASSWORD POSTGRES_PORT APP_BIND_ADDRESS APP_PORT SEED_DEMO_DATA STAFF_PERSISTENT_SESSIONS PUBLIC_BASE_URL COOKIE_SECURE STAFF_EMAIL STAFF_PASSWORD

if [[ ${1:-} == --netbird ]]; then
    [[ -f $env_file ]] || fail "Deploy the application before setting up NetBird access."
    address="$(netbird status --ipv4)"
    [[ $address =~ ^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.[0-9]{1,3}\.[0-9]{1,3}$ ]] ||
        fail "Enroll this server in NetBird first, then run this command again."
    port="$(sed -n 's/^APP_PORT=//p' "$env_file")"
    port="${port:-8000}"
    backup="$(mktemp -p "$root" .env.deploy.backup.XXXXXX)"
    config="$(mktemp -p "$root" .env.deploy.update.XXXXXX)"
    cp -- "$env_file" "$backup"
    sed -E '/^(APP_BIND_ADDRESS|PUBLIC_BASE_URL)=/d' "$env_file" > "$config"
    printf 'APP_BIND_ADDRESS=%s\nPUBLIC_BASE_URL=http://%s:%s\n' "$address" "$address" "$port" >> "$config"
    mv -- "$config" "$env_file"
    if ! "${compose[@]}" up -d --wait --wait-timeout 180 --no-build; then
        mv -- "$backup" "$env_file"
        "${compose[@]}" up -d --no-build || true
        fail "NetBird binding failed; restored the previous configuration."
    fi
    rm -- "$backup"
    printf 'Open http://%s:%s on authorized NetBird devices.\n' "$address" "$port"
    exit 0
fi
[[ $# == 0 ]] || fail "Usage: sudo bash scripts/deploy-ubuntu.sh [--netbird]"

apt-get update
apt-get install -y ca-certificates curl gnupg openssl
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    arch="$(dpkg --print-architecture)"
    cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: ${UBUNTU_CODENAME:-$VERSION_CODENAME}
Components: stable
Architectures: $arch
Signed-By: /etc/apt/keyrings/docker.asc
EOF
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
if ! command -v netbird >/dev/null; then
    curl -fsSL https://pkgs.netbird.io/debian/public.key |
        gpg --batch --yes --dearmor -o /usr/share/keyrings/netbird-archive-keyring.gpg
    chmod a+r /usr/share/keyrings/netbird-archive-keyring.gpg
    printf '%s\n' 'deb [signed-by=/usr/share/keyrings/netbird-archive-keyring.gpg] https://pkgs.netbird.io/debian stable main' > /etc/apt/sources.list.d/netbird.list
    apt-get update
    apt-get install -y netbird
fi

systemctl enable --now docker.service netbird.service
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

if [[ ! -e $env_file ]]; then
    umask 077
    {
        printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)"
        printf '%s\n' 'APP_BIND_ADDRESS=127.0.0.1' 'APP_PORT=8000' 'PUBLIC_BASE_URL=http://localhost:8000' 'SEED_DEMO_DATA=false' 'STAFF_PERSISTENT_SESSIONS=true'
    } > "$env_file"
fi
chmod 600 "$env_file"
if ! grep -Eq '^PII_POSTGRES_PASSWORD=[^[:space:]]+$' "$env_file"; then
    printf '\nPII_POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)" >> "$env_file"
fi
[[ $(sed -n 's/^SEED_DEMO_DATA=//p' "$env_file" | tail -1) == false ]] ||
    fail "The deployment configuration must disable demo seeding."

"${compose[@]}" up -d --build --wait --wait-timeout 180
"${compose[@]}" exec app python -m backend.manage_staff ensure

docker_path="$(command -v docker)"
cat > /etc/systemd/system/thrift-for-good.service <<EOF
[Unit]
Description=Thrift for Good application
Wants=network-online.target netbird.service
Requires=docker.service
After=network-online.target docker.service netbird.service
StartLimitIntervalSec=0

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory="$root"
ExecStart=$docker_path compose --env-file .env.deploy --project-name $project up -d --no-build --wait --wait-timeout 180
Restart=on-failure
RestartSec=15
TimeoutStartSec=210

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now thrift-for-good.service
printf '%s\n' 'The app and PostgreSQL are running.' 'See docs/DEPLOYMENT.md for the NetBird enrollment and linking steps.'
