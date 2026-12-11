# Deploy Thrift for Good

Use **Ubuntu with systemd** for a server that starts automatically after boot without a user signing in. **Windows 11 with Docker Desktop** is supported for a workstation that stays signed in. On Windows Server, use the Ubuntu installer inside a Linux VM configured to start automatically with the host.

Extract the deployment package to a permanent local folder that only trusted administrators can modify. The installer downloads Docker, Compose, NetBird, and the application's dependencies. Docker builds the React frontend and runs it with Python, FastAPI, and PostgreSQL. A separate host installation of Node, React, Python, or PostgreSQL is unnecessary.

## Install and create the first account

**Ubuntu 24.04 LTS** is the recommended server platform. Run this from the extracted folder:

```bash
sudo bash scripts/deploy-ubuntu.sh
```

**Windows 11** requires WSL 2, hardware virtualization, and Microsoft App Installer (WinGet). Open PowerShell as Administrator under the account that will remain signed in and run this from the extracted folder:

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Deploy-Windows.ps1
```

If Windows asks for a reboot to enable WSL, restart and run the same command again. If Docker Desktop prompts for its first-run setup or license acceptance, complete it under the same Windows account and rerun the installer.

The installer waits for PostgreSQL and the app to be healthy, then prompts for a **username or email**, a display name, and a password of at least 12 characters. Password entry is hidden. Sign in at **http://localhost:8000** with that account. This deployment starts with an empty inventory and directory. Re-running the installer preserves the database and keeps the existing account.

## Link devices through NetBird

1. Enroll the server and the phones or computers in the same NetBird network. For an unattended server, use a non-ephemeral server peer enrolled with a one-off setup key. NetBird's `--setup-key-file` option lets you supply the key from a protected local file.
2. Allow the authorized device group to reach the server peer on **TCP 8000** in NetBird's access policies. Keep **Connect on Startup** enabled. For authorized devices that must reconnect unattended, review each peer's **Session Expiration** and **Require login after disconnect** settings in the NetBird dashboard.
3. Once the server has a NetBird IPv4 address, bind the app to it:

   Ubuntu

   ```bash
   sudo bash scripts/deploy-ubuntu.sh --netbird
   ```

   Windows, in the Administrator PowerShell

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Deploy-Windows.ps1 -NetBird
   ```

4. Open the address printed by the script on an authorized device. For the Android installer, add `/android` to the address. Use this NetBird URL in the Android app's **Server** field. Browser and mobile users use the same staff credentials and database.

The installation initially listens on loopback. The NetBird step changes the app binding and new QR links to the server's NetBird address. Use that address when printing new labels. The database remains bound to the server's loopback interface. If the server is re-enrolled and gets a new NetBird address, rerun the linking step before generating more labels.

[NetBird setup keys](https://docs.netbird.io/manage/peers/register-machines-using-setup-keys) · [Connect on Startup](https://docs.netbird.io/client/connect-on-startup) · [Peer session settings](https://docs.netbird.io/manage/settings/enforce-periodic-user-authentication)

## Reset a password

Run the reset from the deployment folder on the server. The app and database should be running.

```bash
sudo bash scripts/reset-password.sh
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\scripts\Reset-Password.ps1
```

Enter the existing username and the new password twice. This signs that account out on all devices. The username and its existing records are preserved.

## Keep the server available

- On Ubuntu, the installer enables Docker, NetBird, and the app at boot and disables system suspend and hibernation. The app's startup service retries if its NetBird address is still coming up.
- On Windows, the installer disables sleep and hibernation while plugged in and registers a task to start the app after the deploying user signs in. Keep that session signed in. Locking the screen is fine. Use Ubuntu for recovery after a reboot without an operator.
- Docker restarts stopped-by-crash app and database containers. The installer sets `STAFF_PERSISTENT_SESSIONS=true` so staff sessions have no server-side idle expiry. The browser or Android WebView can still clear its sign-in cookie, which is issued for up to one year and renewed while in use. Signing out or resetting the password revokes access. Set the option to `false` if you prefer the demo configuration?s seven-day idle expiry. The host still needs power, network connectivity, and a NetBird peer permitted by your account policy.
- Include both PostgreSQL volumes (`postgres_data` and `pii_data`) in a consistent backup, along with the uploads volume and `.env.deploy`. Take the backup during a maintenance window with the app stopped so the databases represent the same point in time. Keep backups under restricted access and in the approved location. Backups from before contact separation still contain donor and customer data. Use the same extracted folder and rerun the installer to rebuild from an updated package.

The authenticated app carries donor and customer information. Keep the service on your private NetBird network and limit the authorized peers. The included Android installer is a signed test build.

[Ubuntu Docker prerequisites](https://docs.docker.com/engine/install/ubuntu/) · [Windows Docker prerequisites](https://docs.docker.com/desktop/setup/install/windows-install/)

## Automatic thank-you emails

Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` (`starttls` for port 587 or `ssl` for port 465), `SMTP_USERNAME`, and `SMTP_PASSWORD` in the server's `.env`, then recreate the app with `docker compose up -d app`. The provider must authorize sending as **hello@thriftforgood.org**. Keep the password in `.env`, outside version control.

A saved named donation sends ?Thank you for donating to Thrift for Good?; a recorded purchase sends ?Thank you for purchasing from Thrift for Good?. These transactional messages go to the linked donor or customer's email when present, regardless of their contact preference. Anonymous donations and walk-in sales without a linked email do not send messages. Messages contain no cause information.

Sending runs in the background after the database commit. Missing SMTP configuration or delivery failure is logged without blocking the donation or sale. There is no automatic retry or historical backfill; a server shutdown during sending can lose a message. Purchases recorded only in Shopify POS currently do not trigger these emails because this app has no Shopify order webhook integration.
