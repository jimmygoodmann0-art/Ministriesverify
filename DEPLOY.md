# Deploying on a paid server (Hostinger VPS and similar)

## 0. Choose the right product
This is a Python/Django + PostgreSQL application. It needs a server you control.

| Works | Does not work |
|---|---|
| **Hostinger KVM VPS** (KVM 1 is enough to start; KVM 2 recommended), DigitalOcean, Hetzner, Contabo, Vultr, Linode, AWS Lightsail, any Ubuntu VPS | Hostinger **shared / Premium / Business web hosting** and "WordPress hosting" (PHP only), Wix/Squarespace-type builders |
| cPanel hosts with "Setup Python App" **and** a PostgreSQL database (see section 10, limited) | Hosts that offer only MySQL/MariaDB |

Minimum server: 1 vCPU, 2 GB RAM, 20 GB disk, Ubuntu 22.04 or 24.04.

## 1. Before you start
1. Buy the VPS. Choose **Ubuntu 24.04** (a "Ubuntu with Docker" template is fine too).
2. Have a domain, for example `verify.yourdomain.gov`.
3. Create a DNS **A record**: `verify` -> your server's IP address. Wait until it resolves (`ping verify.yourdomain.gov`).
   If you use Cloudflare, set the record to "DNS only" (grey cloud) until HTTPS works.
4. In the Hostinger panel (VPS > Firewall) or your provider's firewall, allow only: **22** (SSH), **80**, **443**.

## 2. Prepare the server (once)
Connect: `ssh root@YOUR_SERVER_IP`, then:

    adduser deploy && usermod -aG sudo deploy
    # (copy your SSH key to the new user, then log in as deploy from now on)
    apt update && apt -y upgrade
    apt -y install ufw unattended-upgrades fail2ban
    ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
    curl -fsSL https://get.docker.com | sh
    usermod -aG docker deploy

Log out and back in as `deploy`. Check: `docker compose version`.
Optional but wise: disable SSH password login (use keys only) and root login.

## 3. Put the project on the server
Upload the zip and unpack it (from your computer):

    scp puntland_verify_*.zip deploy@YOUR_SERVER_IP:~
    ssh deploy@YOUR_SERVER_IP
    unzip puntland_verify_*.zip && sudo mv puntland_verify /opt/ && sudo chown -R deploy:deploy /opt/puntland_verify
    cd /opt/puntland_verify

(or `git clone` your private repository into `/opt/puntland_verify`).

## 4. Configure
    cp env_production.txt .env
    nano .env

Replace every `CHANGE-ME`: `DOMAIN`, `ACME_EMAIL`. Everything else is pre-filled with fresh random secrets.
Then lock the file: `chmod 600 .env`.

- **Write down `VERIFY_SIGNING_KEY` somewhere offline.** If it is lost or changed, every printed QR stops working.
- Keep `REQUIRE_2FA=all` for production. Set `SEED_DEMO=0` (demo data is for presentations only).

## 5. Start
    bash scripts/deploy.sh

It creates the database migrations (kept in the project folder), builds the image, starts PostgreSQL, the app and
the HTTPS proxy, and waits until healthy. The first start requests the HTTPS certificate (needs DNS from step 1 and open ports 80/443).
Then open `https://verify.yourdomain.gov/`.

## 6. First login
`https://verify.yourdomain.gov/portal/login/` with the super admin from `.env`. You are guided to set up the
authenticator app and receive recovery codes: **save them**. Afterwards:
1. Change the super admin password (Django admin, `/admin/`) and delete `DJANGO_SUPERUSER_PASSWORD` from `.env`.
2. In `/admin/` create the ministries, document types, staff accounts and memberships.
3. Create each ministry's logo, colour and contact line (Ministry > edit).
4. Check **Portal > Health**: every item should say OK.

## 7. Backups (do this on day one)
    sudo mkdir -p /var/backups/puntland-verify && sudo chown deploy /var/backups/puntland-verify
    bash scripts/backup.sh                   # test it once
    crontab -e                               # then add this line:
    0 3 * * * /opt/puntland_verify/scripts/backup.sh >> /var/log/puntland-backup.log 2>&1

Backups stay on the same server, so also copy them elsewhere: install `rclone`, configure a remote (Google Drive,
Backblaze B2, S3, another server), and set `RCLONE_REMOTE=name:folder` in `.env`; the script then uploads each backup.
Also turn on the provider's **VPS snapshots/backups** (Hostinger offers weekly backups).
**Test a restore** on a spare server before you rely on it: `bash scripts/restore.sh /var/backups/puntland-verify/db-....sql.gz media-....tar.gz`.

## 8. Updating the application
Upload the new zip over the project folder (keep your `.env`), then:

    cd /opt/puntland_verify && bash scripts/deploy.sh

New database fields are handled automatically (migration files are created and applied). Run a backup first.

## 9. Useful commands
    docker compose -f docker-compose.prod.yml logs -f web      # app log
    docker compose -f docker-compose.prod.yml logs -f caddy    # HTTPS / certificate log
    docker compose -f docker-compose.prod.yml ps               # status
    bash scripts/manage.sh createsuperuser                     # more super admins
    bash scripts/manage.sh reset_2fa USERNAME                  # staff lost their phone and recovery codes
    docker compose -f docker-compose.prod.yml restart web

Troubleshooting
- *Certificate error / site not loading*: DNS not pointing at the server yet, or ports 80/443 blocked. Check `logs caddy`.
- *"DisallowedHost" or CSRF errors*: `DOMAIN` in `.env` must be exactly the address people use.
- *App unhealthy*: `logs web`. A missing `.env` value is reported at the top.
- *Server restarted*: everything comes back by itself (`restart: unless-stopped`).

## 10. Other ways to host
- **Ubuntu VPS without Docker**: use PostgreSQL + a Python virtualenv + gunicorn + nginx. Examples are in `deploy/alt/`
  (`puntland-verify.service`, `nginx.conf`). Set the same environment variables as in `.env`. Generate the migrations with
  `python manage.py makemigrations ministries documents verify portal api` once.
- **cPanel "Setup Python App" (Passenger)**: `passenger_wsgi.py` is included. Requires a PostgreSQL database from the host and
  Python 3.10+; set the variables in the app's environment screen, run `pip install -r requirements.txt`, `makemigrations`,
  `migrate`, `collectstatic`. Limited: no automatic HTTPS proxy tuning, backups are your job. MySQL-only hosts cannot run this project.
- **Managed platforms (Render paid, Railway, Fly.io, DigitalOcean App Platform)**: use `render.paid.yaml` as a starting point, or the Dockerfile directly; set the same environment variables and provide PostgreSQL.

## 11. Security checklist for go-live
- [ ] HTTPS works and `http://` redirects to it
- [ ] `.env` is `chmod 600`, not in Git, secrets stored offline too
- [ ] `REQUIRE_2FA=all`; every super admin enrolled; recovery codes stored safely
- [ ] SSH keys only, firewall allows only 22/80/443, `unattended-upgrades` on
- [ ] Daily backup runs, copy exists off-server, restore tested
- [ ] Real PDF signing certificate configured (`PDF_SIGN_P12_BASE64`) so readers trust signatures
- [ ] Portal > Health shows no FIX items
- [ ] The privacy notice and who may issue/approve each document type are agreed with the ministries
