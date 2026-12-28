# Production TLS (Hostinger VPS)

Canonical origin: `https://mojurocket.com`  
WWW: `https://www.mojurocket.com` (valid TLS, then 301 to the apex)  
Certificate lineage: `/etc/letsencrypt/live/mojurocket.com/`  
Names on the certificate: `mojurocket.com` and `www.mojurocket.com`  
ACME: HTTP-01 webroot `/var/www/certbot`

Nginx in Docker (`proxy`, image `nginx:1.27-alpine`) terminates public TLS on ports 80/443. Do not `systemctl reload nginx` unless a host nginx is actually bound to those ports.

`deploy/hostinger/nginx.conf`:

- HTTP `mojurocket.com` + `www.mojurocket.com`: ACME challenge, then 301 to `https://mojurocket.com`
- HTTPS `mojurocket.com`: app proxy (`proxy_locations.conf`)
- HTTPS `www.mojurocket.com`: same certificate, then 301 to `https://mojurocket.com$request_uri`

`scripts/ensure-tls-sans.sh` expands the existing Let's Encrypt lineage when `www` is missing. It must not use `--keep-until-expiring` (that skips expand while the apex-only cert is still valid).

After a certificate change:

```bash
cd /opt/muju-rocket
docker compose exec -T proxy nginx -t
docker compose exec -T proxy nginx -s reload
sudo certbot renew --dry-run
```

GitHub Actions workflow **Hostinger TLS SAN** (`.github/workflows/hostinger-tls.yml`) SSHes and runs `scripts/remote-vps-tls.sh` only: expand SAN, `nginx -t`, reload Docker `proxy`. It does not rebuild application images.
