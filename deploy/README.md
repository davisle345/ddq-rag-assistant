# Deploying on AWS EC2

A small Linux setup for sharing the app with a team: nginx handles HTTPS, oauth2-proxy handles single sign-on, and
the app itself listens only on localhost. Replace `ddq.example.com`, the email domain, the identity provider address
and `<ACCOUNT_ID>` with your own.

| File | Install as | Purpose |
| --- | --- | --- |
| `nginx.conf` | `/etc/nginx/conf.d/ddq.conf` | HTTPS, websocket upgrade, streaming without buffering |
| `oauth2-proxy.cfg` | `/etc/ddq/oauth2-proxy.cfg` | Sign-in through any OIDC provider; secrets go in `/etc/ddq/oauth2-proxy.env` |
| `ddq-rag.service` | `/etc/systemd/system/` | Runs the app as an unprivileged user on 127.0.0.1 |
| `bedrock-invoke-policy.json` | IAM role attached to the instance | The only AWS permission the app needs |

## 1. AWS setup

1. Create an IAM role for EC2 with `bedrock-invoke-policy.json` as its only policy, and enable access to the Claude
   model in the Bedrock console for your region.
2. Launch an instance (Ubuntu or Amazon Linux, 2 vCPU and 4 GB is enough) with that role attached as its instance
   profile. No access keys are created or stored.
3. Security group: allow 443 (and 80, for the redirect) from your office or VPN range only, and SSH from your own IP.
   Port 7860 is never opened, because the app only listens on localhost.
4. Point a DNS name at the instance (an Elastic IP keeps the address stable) and get a certificate, for example with
   certbot.

## 2. The app

```bash
sudo useradd --system --create-home --home-dir /opt/ddq-rag ddq
sudo -u ddq git clone https://github.com/davisle345/ddq-rag-assistant.git /opt/ddq-rag
cd /opt/ddq-rag
sudo -u ddq python3 -m venv .venv
sudo -u ddq .venv/bin/pip install -r requirements.txt
sudo -u ddq cp .env.example .env          # set LLM_PROVIDER=bedrock and AWS_REGION; leave AWS_PROFILE_NAME empty
sudo cp deploy/ddq-rag.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now ddq-rag
```

## 3. Sign-in and HTTPS

1. Register an app with your identity provider (Okta, Entra ID, Google Workspace and so on) with the redirect URI
   `https://ddq.example.com/oauth2/callback`, and limit it to the group that should have access.
2. Install oauth2-proxy, copy `oauth2-proxy.cfg` to `/etc/ddq/`, and put the client ID, client secret and a random
   cookie secret in `/etc/ddq/oauth2-proxy.env` (readable by root only).
3. Install nginx, copy `nginx.conf`, then run `sudo nginx -t && sudo systemctl reload nginx`.

To update later, run `git pull`, then `pip install -r requirements.txt` if the requirements changed, then
`sudo systemctl restart ddq-rag`. Logs are in `journalctl -u ddq-rag`.
