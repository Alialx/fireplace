#!/usr/bin/env bash
# Sets up Fireplace and its database inside a Sprite: bash deploy/setup-sprite.sh
# Safe to run again: it keeps the database and an existing .env.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d /.sprite ]; then
  echo "Run this inside a Sprite. See 'Try it yourself' in README.md." >&2
  exit 1
fi

if [ ! -f .env ]; then
  read -rsp "Sprites token (hidden): " token && echo
  read -rp "Repositories Fireplace may open pull requests in (OWNER/NAME, comma-separated): " repositories
  if [ -z "$token" ]; then
    echo "A Sprites token is needed." >&2
    exit 1
  fi
  (umask 077 && printf '%s\n' \
    "SPRITES_TOKEN=$token" \
    "FIREPLACE_GITHUB_REPOSITORIES=$repositories" \
    "FIREPLACE_DATABASE_URL=postgresql:///fireplace?host=/var/run/postgresql" > .env)
fi

if ! command -v psql > /dev/null; then
  echo "Installing PostgreSQL. This takes about a minute."
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq postgresql > /dev/null
fi
for _ in $(seq 30); do pg_isready -q && break; sleep 1; done
user=$(id -un)
# The database only accepts this Sprite's own user, so it needs no password.
query() { sudo -u postgres psql -Atc "$1"; }
[ "$(query "select 1 from pg_roles where rolname = '$user'")" ] || sudo -u postgres createuser "$user"
[ "$(query "select 1 from pg_database where datname = 'fireplace'")" ] ||
  sudo -u postgres createdb -O "$user" fireplace

if ! command -v oasdiff > /dev/null; then
  echo "Installing oasdiff."
  work=$(mktemp -d)
  curl -fsSL -o "$work/oasdiff.tar.gz" \
    https://github.com/oasdiff/oasdiff/releases/download/v1.46.0/oasdiff_1.46.0_linux_amd64.tar.gz
  echo "f426537c8798109d096d2b72e63b02bfcc1de03f3b732c215032b872f76b39c9  $work/oasdiff.tar.gz" |
    sha256sum --check --quiet
  tar xzf "$work/oasdiff.tar.gz" -C "$work" oasdiff
  sudo install "$work/oasdiff" /usr/local/bin/oasdiff
  rm -r "$work"
fi

uv sync --frozen --no-dev --all-packages
uv run --no-sync python -m fireplace.setup
uv run --no-sync python -m fireplace.check
