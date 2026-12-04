# Deployment example

A small Linux set-up for sharing the app with a team. Replace `ddq.example.com`, the email domain and the identity
provider address with your own.

| File | Install as | Purpose |
| --- | --- | --- |
| `nginx.conf` | `/etc/nginx/conf.d/ddq.conf` | HTTPS, websocket upgrade, streaming without buffering |
| `oauth2-proxy.cfg` | `/etc/ddq/oauth2-proxy.cfg` | Sign-in through any OIDC provider; secrets come from `/etc/ddq/oauth2-proxy.env` |
| `ddq-rag.service` | `/etc/systemd/system/` | Runs the app as an unprivileged user on 127.0.0.1 |
| `bedrock-invoke-policy.json` | IAM role of the instance | The only AWS permission the app needs |

```bash
sudo useradd --system --home /opt/ddq-rag ddq
sudo -u ddq git clone https://github.com/davisle345/ddq-rag-assistant.git /opt/ddq-rag
cd /opt/ddq-rag && sudo -u ddq python3 -m venv .venv && sudo -u ddq .venv/bin/pip install -r requirements.txt
sudo cp deploy/ddq-rag.service /etc/systemd/system/ && sudo systemctl enable --now ddq-rag
```

oauth2-proxy and nginx are installed from their own packages; start oauth2-proxy with
`oauth2-proxy --config /etc/ddq/oauth2-proxy.cfg` (or its packaged service).
