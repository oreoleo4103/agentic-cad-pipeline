# Server setup (Fujitsu Futro S930)

Assumes Debian 12/13 or Ubuntu Server, a user `leo`, and the repo at `/home/leo/agentic-cad-pipeline`.
Adjust paths in `cadpipe.service` if yours differ.

## 1. Packages
```bash
sudo apt update
sudo apt install -y git python3 python3-venv libgl1   # libgl1: OCP (build123d) needs it even headless
curl -LsSf https://astral.sh/uv/install.sh | sh        # uv (Python env manager)
curl -fsSL https://tailscale.com/install.sh | sh        # Tailscale
sudo tailscale up
```

## 2. Repo + Python env
```bash
git clone <your remote> ~/agentic-cad-pipeline
cd ~/agentic-cad-pipeline/app/server
uv venv --python 3.12
uv pip install -e ".[dev]"
uv run pytest            # should pass without an API key
```
git needs an identity for the approve-commits:
```bash
git config --global user.name "LK"
git config --global user.email "<you>"
```

## 3. Config
```bash
cp ~/agentic-cad-pipeline/app/deploy/cadpipe.env.example ~/agentic-cad-pipeline/app/deploy/cadpipe.env
nano ~/agentic-cad-pipeline/app/deploy/cadpipe.env      # put the OpenRouter key in
chmod 600 ~/agentic-cad-pipeline/app/deploy/cadpipe.env
```
Set a monthly credit limit on the key in the OpenRouter dashboard. On first start this key is imported as
"main" with a profile "Default" into `app/.state/keys.yaml` (mode 600). Add more keys and profiles (key + models)
on the Settings page; a key can be an OpenRouter or a Mistral key (detected from its format, or pick it).

## 4. Service
```bash
sudo cp ~/agentic-cad-pipeline/app/deploy/cadpipe.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cadpipe
curl http://127.0.0.1:8420/api/health
```

## 4b. Web app
The server has no Node. Build the site on the desktop and copy `dist/` over; the backend serves it at `/`
straight from disk, so no restart is needed. Repeat after every frontend change (logo and icons included).
```bash
npm --prefix app/web ci          # once, or after package.json changes
npm --prefix app/web run build
rsync -a --delete app/web/dist/ futro:agentic-cad-pipeline/app/web/dist/
```
Browsers cache the tab icon hard: after an icon change, Ctrl+Shift+R or reopen the tab.

## 5. Tailnet-only HTTPS
```bash
sudo tailscale serve --bg 8420
tailscale serve status        # shows the https://<machine>.<tailnet>.ts.net URL
```
Don't use `tailscale funnel` (that would make it public).

## 6. Print output folder, synced through Nextcloud
Approved STLs go to `/srv/print-out/<filament>/<project>/<part>[__xN].stl`. Nextcloud mounts that folder
as Local external storage, so it syncs to my devices. Sync is one way: the pipeline only writes; I delete
files from my devices after printing, and they drop out of the queue page.

Nextcloud runs in Docker (`/opt/nextcloud/compose.yml`, service `app`, container `nextcloud-app`); its
`www-data` is uid/gid 33, same as the host's `www-data`. The shared group is therefore the host `www-data`
group (gid 33): it is the container user's primary group, so no `group_add` is needed (Apache would drop
supplementary groups anyway when it switches to www-data).

Folder: owned by me, group `www-data`, mode 2775 (setgid, so new files and folders keep the group).
`cadpipe.service` sets `UMask=0002` so the folders it creates stay group-writable and Nextcloud can delete.
```bash
sudo mkdir -p /srv/print-out
sudo chown leo:www-data /srv/print-out
sudo chmod 2775 /srv/print-out
sudo usermod -aG www-data leo           # takes effect for new logins / after restarting cadpipe
```

Bind-mount it read-write into the Nextcloud container: add to `services.app.volumes` in
`/opt/nextcloud/compose.yml`
```yaml
      - /srv/print-out:/mnt/print-out
```
and recreate the container:
```bash
cd /opt/nextcloud && sudo docker compose up -d app
```

Enable External storage and add a "Local" storage for the mount, with "Check for changes: once every
direct access" (`filesystem_check_changes = 1`):
```bash
occ() { sudo docker exec -u www-data nextcloud-app php occ "$@"; }
occ app:enable files_external
occ files_external:create "Print out" local null::null -c datadir=/mnt/print-out   # prints the mount id
occ files_external:option <id> filesystem_check_changes 1
occ files_external:applicable --add-user <nextcloud user> <id>   # optional: only my account
occ files_external:verify <id>
```
(Same thing in the web UI: Administration settings → External storage → Local, folder `/mnt/print-out`,
gear icon → "Check for changes: Once every direct access".)

Point the pipeline at it in `cadpipe.env` and restart:
```bash
CADPIPE_PRINT_OUT=/srv/print-out
sudo systemctl restart cadpipe
```

## Notes
- One job runs at a time. Renders are CPU-bound; expect seconds to tens of seconds per iteration on this box.
- The runner executes model-written Python (`part.py`) as the service user. It runs in a subprocess with a
  timeout but is not sandboxed. Keep the service user unprivileged.
