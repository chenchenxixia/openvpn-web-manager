# OpenVPN Web Manager

**English** | [简体中文](README.md) | [繁體中文](README.zh-TW.md)

A lightweight web admin panel for OpenVPN: **username/password authentication, account and group management, live status, server configuration, and one-click client config delivery**.

The backend uses only the Python 3 standard library (zero third-party dependencies), and the frontend is plain HTML/CSS/JS. A single-file backend plus static pages makes it easy to run in Docker on a NAS, router, or mini PC.

> Originally built for an OpenVPN container on a Synology NAS; verified in a Docker 24.0.2 environment.

## Credits

The VPN server capability in this project comes from the following open-source projects. This project **only adds the web panel and account authentication logic**; it does not reimplement VPN:

- **[hwdsl2/docker-openvpn](https://github.com/hwdsl2/docker-openvpn)** — the base image `hwdsl2/openvpn-server` (Alpine + OpenVPN + EasyRSA, automatic PKI setup) is developed and maintained by **HWDSL2**. Thanks to the author and all contributors. This project is not affiliated with hwdsl2; it only uses the publicly available image.
- **[OpenVPN](https://openvpn.net/community/)** — the actual VPN server and client implementation.
- **[EasyRSA](https://github.com/OpenVPN/easy-rsa)** — certificate authority tooling (bundled in the upstream image).
- **[python:3.11-alpine](https://hub.docker.com/_/python)** — base image for the management panel, maintained by Docker.

If these upstream projects help you, please give them a star ⭐.

---

## Features

- **Username/password authentication** — clients do not need individual certificates; the account itself is the credential (`verify-client-cert none` + `auth-user-pass-verify`).
- **Dashboard** — service status, start time, VPN gateway/subnet, total RX/TX traffic, and online clients (real-time rate, connection duration, client IP, VPN IP).
- **Live actions** — disconnect (`kill` via the management interface), network block (iptables DROP inside the container), rate limit (`tc` inside the container).
- **Account management**:
  - Name, username, password (optionally generated), expiry (by number of days or a specific date)
  - Groups (tree structure with a default group), fixed IP, per-account online limit
  - Enable/disable, phone number, multi-line notes
  - Search, pagination, one-click `.ovpn` download
  - Edit dialog shows the stored password; export the current page (filtered + paged) as CSV including passwords
- **Group management** — tree groups, sorting, rename, delete (the default group cannot be deleted).
- **Server configuration** — edit port, protocol, VPN subnet, max clients, keepalive, pushed routes, etc. online; `server.conf` can also be edited directly.
- **Client configuration** — maintain a single `remote` address and generate `.ovpn` files on the fly using the current `server.conf` port/protocol (with CA and tls-crypt key embedded).
- **Connection history / audit log** — SQLite records connection sessions and all administrative actions.
- **Certificate backup** — one-click bundle of CA, server certificate, keys, account database, and configuration (store it safely after downloading).
- **Administrator** — default account plus password change after login; the login page includes a "Forgot password?" hint with an in-container reset command.

---

## Architecture

```
                    ┌─────────────────────────────┐
  browser ──HTTP──▶ │  openvpn-manager            │
                    │  python:3.11-alpine         │
                    │  app.py + static/           │
                    │  :8089                      │
                    └───────┬──────────┬──────────┘
                            │          │ /var/run/docker.sock
                 shared     │          │ (restart / exec iptables, tc)
                 data volume▼          ▼
                    ┌─────────────────────────────┐
                    │  openvpn                    │
                    │  hwdsl2/openvpn-server      │
                    │  UDP 1194 / tun             │
                    │  /etc/openvpn               │
                    └─────────────────────────────┘
```

- Both containers use **host networking** (the management port and the VPN port listen directly on the host).
- `openvpn` and `openvpn-manager` **share the same `/etc/openvpn` data volume**.
- `openvpn-manager` mounts `docker.sock` to restart the VPN container and run `iptables`/`tc` inside it.
- Restarting the manager does not affect the VPN; restarting the `openvpn` container disconnects all clients.

---

## Project layout

```
.
├── app/
│   ├── app.py                 # backend (HTTP API + monitoring + Docker control)
│   ├── verify.sh              # OpenVPN auth-user-pass-verify script
│   ├── reset-pass.sh          # Reset the administrator password inside the container
│   └── static/
│       ├── index.html
│       └── app.js
├── config/
│   └── server.conf.example    # server config template (password auth)
├── tools/
│   └── dds.py                 # tiny helper to control containers via docker.sock without docker CLI
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── README.md                 # Simplified Chinese (default)
├── README.en.md              # English
└── README.zh-TW.md
```

---

## Quick start

### 1. Prepare the directory

```bash
git clone <this-repo> openvpn-web-manager
cd openvpn-web-manager
mkdir -p data
```

### 2. Start OpenVPN and generate certificates

```bash
docker compose up -d openvpn
docker compose logs -f openvpn     # wait until CA / server certificates are generated
```

After the first start, `data/` should contain `server/ca.crt`, `server/server.crt`, `server/server.key`, `server/dh.pem`, `server/tc.key`, and related files.

> Initialization details may differ between `hwdsl2/openvpn-server` versions. If the directory layout differs, follow the image documentation and adjust the paths in `server.conf` accordingly.

### 3. Install the password-auth configuration

```bash
# server config: port / subnet / auth script, etc.
cp config/server.conf.example data/server/server.conf

# the auth script must be executable
cp app/verify.sh data/verify.sh
chmod 755 data/verify.sh

# empty account database (or create the first account in the panel)
touch data/accounts.tsv
```

### 4. Start the management panel

```bash
cp .env.example .env
# edit .env: at least change OVPN_ADMIN_PASS and OVPN_PUBLIC_ADDR
docker compose up -d --build manager
```

A prebuilt image is published on Docker Hub as `chenchenxixi/openvpn-web-manager:latest`. To use it instead of building locally:

```bash
docker pull chenchenxixi/openvpn-web-manager:latest
OVPN_MANAGER_IMAGE=chenchenxixi/openvpn-web-manager:latest docker compose up -d --no-build manager
```

Open `http://<host-ip>:8089` and log in with the administrator account from `.env`.

### 5. Create an account and deliver the config

1. Create an account under **Accounts** (leave the password empty to generate one; it is shown once).
2. Under **Client config**, enter the address clients should connect to (LAN IP / public IP / DDNS domain).
3. Click **.ovpn** on the account row, then import the file into an OpenVPN client.

> For internet access, forward **UDP 1194** to the host on your router/firewall. If you change the port, the client config follows `server.conf` automatically.

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `OVPN_DATA_DIR` | `/etc/openvpn` | Data directory (shared with the openvpn container) |
| `OVPN_WEB_PORT` | `8089` | Management panel listen port |
| `OVPN_ADMIN_USER` | `admin` | Administrator account created on first init |
| `OVPN_ADMIN_PASS` | `admin123` | Administrator password on first init (**change it**) |
| `OVPN_PUBLIC_ADDR` | empty | Default `remote` address for client `.ovpn` files |
| `OVPN_CONTAINER` | `openvpn` | VPN container name (used for restart/exec) |
| `OVPN_MGMT_HOST` | `127.0.0.1` | OpenVPN management interface host |
| `OVPN_MGMT_PORT` | `7505` | OpenVPN management interface port |
| `DOCKER_HOST` / socket | `/var/run/docker.sock` | The socket is hard-coded in the code |

The administrator account/password are written **only when the database is initialized for the first time**; afterwards use **Change password** in the top-right corner of the panel.

If you forget the administrator password, run this inside the manager container and replace `<new-password>` with a password of at least 6 characters:

```sh
sh /etc/openvpn/reset-pass.sh <new-password>
```

It is equivalent to `python3 /app/app.py reset-password <new-password>`.

---

## Accounts and authentication

`accounts.tsv` is tab-separated with 11 columns:

```
username  pass_hash  expire_ts  group  fixed_ip  max_online  name  enabled  phone  remark  password
```

| Column | Description |
|---|---|
| 1 | Username |
| 2 | Password SHA-256 (hex) |
| 3 | Expiry timestamp (seconds); `0` means never expires |
| 4 | Group id |
| 5 | Fixed VPN IP (optional) |
| 6 | Max concurrent sessions for this account |
| 7 | Display name |
| 8 | Enabled (`1`/`0`) |
| 9 | Phone number |
| 10 | Notes (JSON-encoded, multi-line supported) |
| 11 | Plaintext password (for display/export; empty for accounts created before this column existed) |

`app/verify.sh` reads this file during OpenVPN authentication: it checks that the account exists, is enabled, has a matching password hash, and has not expired. Column 11 is only used by the panel to display and export passwords; `verify.sh` still validates against column 2. Accounts created before column 11 was introduced have it empty and need a password reset in the edit dialog before the password can be viewed. Fixed IPs are delivered through `ccd/<username>` (`ifconfig-push`).

> Note: fixed IPs use `topology subnet`; the `ifconfig-push` netmask must match the VPN subnet. After changing the VPN subnet, update every account with a fixed IP.

---

## Server configuration

Common options managed by the panel in `server.conf`:

- `port` / `proto`
- `server <network> <netmask>` (CIDR input supported; converted on save)
- `max-clients`
- `keepalive <interval> <retry>`
- `push "route ..."` (pushed routes, CIDR supported)
- `push "redirect-gateway def1 bypass-dhcp"` (full-tunnel switch)

Notes:

- With `topology subnet`, the VPN gateway is always the first address of the subnet (e.g. `10.8.0.0/24` → `10.8.0.1`); there is no separate directive, and the panel derives it automatically.
- Saving the configuration requires restarting the VPN service; the restart disconnects online clients.
- Authentication-related lines (`auth-user-pass-verify`, `verify-client-cert none`, `username-as-common-name`, `client-config-dir`, `status`, `management`) should not be removed; the panel validates them.

---

## API overview

All endpoints except `/api/login` require `Authorization: Bearer <token>`.

| Method | Path | Description |
|---|---|---|
| POST | `/api/login` | Log in and return a token |
| POST | `/api/logout` | Log out |
| GET | `/api/overview` | Dashboard data |
| GET | `/api/clients` | Online clients |
| POST | `/api/client/<cn>/<action>` | `kill` / `block` / `unblock` / `limit` |
| GET/POST | `/api/accounts` | List / create accounts |
| GET | `/api/accounts/export` | Export the current filtered page as CSV (includes passwords) |
| GET | `/api/accounts/<username>` | Account details (includes password) |
| PUT/DELETE | `/api/accounts/<username>` | Update / delete an account |
| GET | `/api/accounts/<username>/ovpn` | Download that account's `.ovpn` |
| GET/POST | `/api/groups` | List / create groups |
| PUT/DELETE | `/api/groups/<gid>` | Update / delete a group |
| POST | `/api/groups/sort` | Reorder groups |
| GET/POST | `/api/config` | Read / save structured server.conf settings |
| POST | `/api/service/restart` | Restart the VPN container |
| GET | `/api/history` | Connection history |
| GET | `/api/logs` | Audit log |
| GET/POST | `/api/settings` | System settings |
| GET/POST | `/api/clientcfg` | Shared client `remote` address |
| GET | `/api/clientcfg/ovpn` | Download the generic `client.ovpn` |
| POST | `/api/change_pass` | Change the administrator password |
| GET | `/api/cert/backup` | Download a tar.gz backup of certificates/accounts |

---

## Security notes

This is an **internal-network management tool**. Please note:

1. **Do not expose it directly to the public internet.** If remote management is required, put it behind an HTTPS reverse proxy and add access control (VPN, IP allowlist, Basic Auth, etc.).
2. **Change the default administrator password** (`admin123`) immediately; prefer setting a strong password via `OVPN_ADMIN_PASS`.
3. Mounting `docker.sock` is equivalent to host root access; restrict who can reach the container and panel.
4. The certificate backup contains the **CA private key, server private key, and account database**. Store it offline and never commit it to a repository.
5. A `.ovpn` file contains the CA certificate and tls-crypt key — it is equivalent to a server trust credential. Do not share it publicly.
6. Account passwords are stored as unsalted SHA-256 in column 2 (matching the OpenVPN `verify.sh` check). Column 11 also stores the plaintext password so the panel can display and export it — restrict access to the data directory and backups accordingly. This project is designed as a lightweight internal tool, not for high-security environments.

The repository's `.gitignore` excludes certificates, keys, the account database, SQLite databases, logs, and `.ovpn` files. Still, double-check before committing.

---

## Known limitations / notes

- **Status log format**: supports both OpenVPN status v1 (`CLIENT LIST` + `ROUTING TABLE`) and v3 (`CLIENT_LIST`). Parsing only v3 leaves the online list and connection history empty.
- **Connection history deduplication**: do not rely on in-memory state alone (a manager restart would insert the same connection again); compare against open rows in the database using `connected_since`.
- **Timestamps**: containers usually run in UTC; parse status times with UTC conversion.
- **Changing the subnet**: already-issued fixed IPs, `ccd` files, and client configs must be updated together.
- **Concurrent logins**: `duplicate-cn` allows one account to connect from multiple devices; combine it with the per-account online limit.
- **No docker CLI**: `tools/dds.py` can run `ps / mounts / exec / cpout / cpin` directly through `docker.sock`, which is handy for maintenance inside a container.

---

## Development

```bash
# run the backend locally (no real OpenVPN needed; useful for UI/API work)
OVPN_DATA_DIR=/tmp/ovpn-data OVPN_WEB_PORT=8089 python3 app/app.py
```

The management UI lives in `app/static/`; just refresh after editing (the backend disables caching for static assets).

---

## License

The code in this repository is licensed under the **MIT License** (see `LICENSE`).

Note that third-party components such as the `hwdsl2/openvpn-server` image, OpenVPN, and EasyRSA are **not** covered by this repository's MIT license; they follow their own upstream licenses. This project only references them as containers and does not redistribute their code. Read the upstream license terms before use.
