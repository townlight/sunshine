# Linux server install (standalone Townlight Records)

This guide installs Townlight Records v1.8.3 on one Linux server in your town hall. Staff use it from any modern browser on the town network. Nothing is installed on their PCs.

## What you need

- A server running **Ubuntu 22.04 or 24.04**, or **Debian 12** (64-bit x86).
- **32 GB of RAM** minimum. The installer stops on machines with less. A 32 GB machine passes.
- **50 GB or more free disk space**. The installer warns below 50 GB.
- **Internet access while you install**. The installer downloads Docker, the program, and the AI models.
- A user account that can run `sudo`.
- **No GPU is needed.** Records uses the CPU. If AMD ROCm is already installed, the installer uses it automatically.

## Install

1. Log in to the server with your normal sudo user. Open a terminal.

2. If `git` is missing (`git --version` says "command not found"), install it:

   ```bash
   sudo apt update && sudo apt install -y git
   ```

3. Download Townlight Records v1.8.3:

   ```bash
   git clone https://github.com/townlight/sunshine.git
   cd sunshine
   ```

4. Run the installer. Use `bash install.sh` (the script is not marked executable, so `./install.sh` gives "Permission denied"):

   ```bash
   bash install.sh
   ```

   The first time, the script sees Docker is missing. It installs Docker, adds your user to the `docker` group, and stops with this message:

   ```text
   Docker is installed, but your current shell is not in the 'docker' group yet.
   Log out and back in (or run: newgrp docker), then run ./install.sh again.
   ```

5. Log out of the server and back in. This makes the `docker` group apply. (Or run `newgrp docker` in the same terminal.) Go back to the folder and run the installer again (use `bash install.sh`, not `./install.sh` from the message above):

   ```bash
   cd sunshine
   bash install.sh
   ```

6. The installer now sets everything up. Follow the prompts:

   - **Admin password and encryption key.** The screen prints a generated admin password and a separate encryption key. **Copy both now** and store them in your password manager. The password is also saved in `data/secrets/first_admin_password`. The encryption key is saved only in `.env` (`ENCRYPTION_KEY`). Back the key up **separately** from your database backups: without it, saved connector credentials cannot be read. Press **Enter** when you have copied them.
   - **Portal mode.** It asks `Install in public mode? [y/N]`. Press **Enter** for private mode (staff only, the default). Type `y` only if residents should get a public landing page and sign-up.
   - **AI model.** It lists four Gemma 4 models and asks `Enter 1-4 (or press Enter for default gemma4:e4b)`. Press **Enter** for the default. The default fits a 32 GB machine. Models 3 and 4 need more memory.
   - The installer builds the program, prepares the database, starts 7 services (database, cache, AI runtime, API, worker, scheduler, web page), and downloads two AI models (about 10 GB). This took about 4-5 minutes on a fast connection.

   When it finishes, the screen shows `Installation complete!` with your web address and API address.

   To change the web port (default 8080) or API port (default 8000), add `TOWNLIGHT_RECORDS_WEB_PORT=8080` and `TOWNLIGHT_RECORDS_API_PORT=8000` to `.env` before starting. For an unattended install, set `TOWNLIGHT_RECORDS_PORTAL_MODE` (`private` or `public`) and `TOWNLIGHT_RECORDS_SELECTED_MODEL` (for example `gemma4:e4b`) before running `bash install.sh` to skip the portal and model prompts.

## First sign-in

1. Find the server's network address:

   ```bash
   hostname -I
   ```

   Use the first address shown.

2. On the server itself, open `http://localhost:8080`. From another PC on the town network, open `http://<server-address>:8080` (for example `http://192.168.1.50:8080`).

3. Sign in with email `admin@example.gov` (or the `FIRST_ADMIN_EMAIL` in `.env`) and the generated password printed during install (stored in `data/secrets/first_admin_password`).

4. Records asks you to choose a new password on first sign-in. Choose one and sign in with it.

The API runs at `http://<server-address>:8000`. Its health check is `http://<server-address>:8000/health`.

## Reach it from staff PCs

The web page listens on port 8080. If the server's firewall is on, open that port:

```bash
sudo ufw status
sudo ufw allow 8080/tcp
```

(Only run the second command if the first says the firewall is active.)

Staff then open `http://<server-address>:8080` in any browser.

Records serves plain HTTP, not HTTPS. Keep it on your internal town network. Do not forward port 8080 from the internet without putting HTTPS in front of it.

Records uses the Docker network `172.29.0.0/24` and gives the bundled web frontend the fixed address `172.29.0.10` (the API trusts that address as its reverse proxy for per-visitor rate limits). If another stack on the same server already uses that range, change all three values together in `.env` before starting: `TOWNLIGHT_RECORDS_DOCKER_SUBNET` (for example `172.30.0.0/24`), `TOWNLIGHT_RECORDS_DOCKER_IP_RANGE` (for example `172.30.0.128/25`), and `TOWNLIGHT_RECORDS_FRONTEND_IP` (for example `172.30.0.10`). The `ip_range` keeps other containers from taking the frontend's fixed address. Townlight Meetings uses `172.28.0.0/24` by default, so Records and Meetings can run on the same server without changing these defaults.

## What to back up

The Linux server install does not include a backup command or script. Back up these items yourself, on a schedule:

- **The encryption key** — the `ENCRYPTION_KEY` line in `.env`. Keep this copy somewhere **separate** from your database backups (for example a password manager under IT control). Without the key, saved connector credentials in the database cannot be read.
- **`.env`** — the whole settings file.
- **`data/secrets/`** — contains `jwt_secret` and `first_admin_password`.
- **The database** — make a dump with the database container:

  ```bash
  cd ~/sunshine
  docker compose exec -T postgres pg_dump -U townlight_records townlight_records | gzip > backup_$(date +%Y%m%d).sql.gz
  ```

- **Uploaded documents** — they live in a Docker volume, not in the `sunshine` folder. Copy `/var/lib/docker/volumes/sunshine_uploads/_data` with `sudo` (the volume name starts with the folder name, `sunshine_`).
- **Agent Access settings** — policy, hashed agent tokens, and the agent audit log live in the `sunshine_agent_access` Docker volume (`/data/agent-access/townlight-records.json` inside the API container). Copy `/var/lib/docker/volumes/sunshine_agent_access/_data` with `sudo`. The related settings (`TOWNLIGHT_RECORDS_PUBLIC_AGENTS_ENABLED`, `TOWNLIGHT_RECORDS_AI_TRAINING_ALLOWED`, `TOWNLIGHT_RECORDS_DELEGATED_AGENTS_ENABLED`, `TOWNLIGHT_RECORDS_AGENT_RATE_LIMIT_PER_MINUTE`) are in `.env`. The `.env` values seed the policy only when the sidecar file is first created; once the saved sidecar exists, the saved policy wins, so changing `.env` later does not override settings saved through the operator API.

The database and other data also live in Docker volumes (`sunshine_pgdata`, `sunshine_uploads`, `sunshine_redisdata`, `sunshine_ollamadata`, `sunshine_cache`, `sunshine_agent_access`). They survive restarts and program updates. Removing them deletes your data.

To restore a database dump into a fresh install:

```bash
gunzip -c backup_YYYYMMDD.sql.gz | docker compose exec -T postgres psql -U townlight_records townlight_records
```

Restore the `.env`, encryption key, and `data/secrets/` files alongside it.

## Updating

There is no automatic updater and no separate update command in the repo. To update to a newer version:

1. Back up first (see above).
2. On an existing install, stop and remove the old containers and Docker network first with `docker compose down`. **Never add `-v`** — that deletes the data volumes. (Older Docker Compose versions refuse to remove a changed network while other services are still attached; `down` removes the containers and network while keeping all named volumes.)
3. Pull the latest files and run the installer again:

   ```bash
   cd ~/sunshine
   docker compose down
   git pull
   bash install.sh
   ```

The installer also stops any running services safely before recreating them. It keeps your existing `.env` and secrets, rebuilds the program, runs database migrations, and restarts the services. It skips the model download if a supported model is already present.

## Stopping, starting, and checking

Run these from the `sunshine` folder.

```bash
cd ~/sunshine
docker compose ps          # list the 7 services and whether they are running
docker compose ps -a       # also show stopped services
docker compose logs api    # show the API log (add -f to follow live)
docker compose stop        # stop everything (data is kept)
docker compose up -d       # start everything again
```

After a server reboot, all services start again by themselves. You do not need to run anything.

## Troubleshooting

- **`Permission denied` when running `./install.sh`** — run `bash install.sh` instead.
- **`Docker is installed, but your current shell is not in the 'docker' group yet...`** — log out and back in, or run `newgrp docker`, then run `bash install.sh` again.
- **`ERROR: Townlight Records requires a minimum of 32 GB RAM ... Found: X GB`** — the server does not have enough RAM. Below about 29 GB the installer stops, because the operating system reserves part of the memory.
- **`WARNING: Less than 50 GB free disk space`** — free up disk space before continuing; the models need room.
- **`[WARN] API health check timed out. Check logs with: docker compose logs api`** — the install may still finish. Wait a minute and check `docker compose ps`, then read `docker compose logs api`.
- **A model download failed** — pull it again by hand:

  ```bash
  docker compose exec ollama ollama pull nomic-embed-text
  docker compose exec ollama ollama pull gemma4:e4b
  ```

- **Staff PCs cannot open the page** — check `docker compose ps` shows `frontend` running, check the firewall allows port 8080 (`sudo ufw status`), and use the server's network address from `hostname -I`, not `localhost`.

## Microsoft 365 connectors

To connect SharePoint document libraries or Microsoft 365 mailboxes, follow [the Microsoft 365 connectors admin guide](m365-connectors-admin-guide.md).
