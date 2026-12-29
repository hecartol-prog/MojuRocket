# Credential rotation

A production VPS root password and a Supabase service-role key / JWT secret
were previously stored in git (`scripts/hotfix_deploy.py` and
`.env.production`). Treat every copy of those values as compromised.

Do not paste secret values into tickets, chat, or this repository.

## Required manual steps

1. **VPS root password**
   - Set a new root password on the Hostinger VPS (or disable password SSH).
   - Confirm SSH key login works for the deploy user.
   - Disable password authentication in `sshd_config` (`PasswordAuthentication no`).
2. **Supabase service role key**
   - In the Supabase dashboard, rotate the service-role key.
   - Put the new value only in `/opt/muju-rocket/.env` on the VPS and in the
     operator secret store. Never commit it.
3. **Supabase JWT secret**
   - Rotate the JWT secret in the Supabase project if the dashboard still
     exposes a legacy HMAC secret.
   - Existing user sessions will need to sign in again after rotation.
4. **Git history**
   - Removing the values from `HEAD` is not enough. The secrets remain in
     historical commits. Revoke/rotate them even after this change lands.
5. **Verification redirect URLs**
   - Supabase Auth → URL configuration: Site URL = production `APP_URL`.
   - Redirect allow-list: production `/verify-email` and `/app` paths.
   - Do not rely on `http://localhost:3000` for production.
6. **Stripe**
   - Production `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET` must be set
     on the VPS. Leave `ALLOW_DEV_PAYMENTS=false` in production.
7. **SSH deploy**
   - GitHub Actions secrets: `HOSTINGER_SSH_HOST`, `HOSTINGER_SSH_USER`,
     `HOSTINGER_SSH_KEY`.
   - Local hotfix deploy: `HOSTINGER_SSH_HOST`, optional
     `HOSTINGER_SSH_KEY_PATH`. Password auth is not supported.
