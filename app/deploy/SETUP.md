# Server setup (Fujitsu Futro S930)

Assumes Debian 12/13 or Ubuntu Server, a user `leo`, and the repo at `/home/leo/agentic-cad-pipeline`.
Adjust paths in `cadpipe.service` if yours differ.

## 1. Packages
```bash
sudo apt update
sudo apt install -y git python3 python3-venv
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
Set a monthly credit limit on the key in the OpenRouter dashboard.

## 4. Service
```bash
sudo cp ~/agentic-cad-pipeline/app/deploy/cadpipe.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cadpipe
curl http://127.0.0.1:8420/api/health
```

## 5. Tailnet-only HTTPS
```bash
sudo tailscale serve --bg 8420
tailscale serve status        # shows the https://<machine>.<tailnet>.ts.net URL
```
Don't use `tailscale funnel` (that would make it public).

## 6. Print files
Approved parts land in `~/agentic-cad-pipeline/print/` on the server. Download them from the queue page in the
web UI and open them in Bambu Studio. There is no network share.

## Notes
- One job runs at a time. Renders are CPU-bound; expect seconds to tens of seconds per iteration on this box.
- The runner executes model-written Python (`part.py`) as the service user. It runs in a subprocess with a
  timeout but is not sandboxed. Keep the service user unprivileged.
