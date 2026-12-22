# Setting up the job app on your Mac

These steps run the app on your Mac and let you reach it from your iPhone through Tailscale. Run all commands in Terminal, from the repo folder unless a step says otherwise.

## 1. Prerequisites

- Python 3.13 must be installed.
- Google Chrome must be installed. The app drives your installed Chrome directly, so there is nothing to run for Playwright (do NOT run `playwright install`).
- Install `uv` (Homebrew may not be writable on this Mac) and set up the project:

```
python3 -m pip install --user uv
~/Library/Python/3.13/bin/uv sync
```

If `uv sync` fails with a certificate error, run `~/Library/Python/3.13/bin/uv sync --native-tls`. That makes uv use the Mac's keychain, the same way the app does (below).

The app verifies every HTTPS connection (Google sign-in included) against the Mac's keychain, through the `truststore` package. This matters on a managed Mac whose network re-signs web traffic with a company certificate: Python's built-in certificate list does not include that certificate, but the keychain does. Never turn TLS checking off to get around certificate errors.

## 2. Node, for building the phone app

1. Download Node 22 LTS for macOS Apple Silicon (`darwin-arm64`, a `.tar.gz`) from https://nodejs.org/en/download.
2. Check the download against the checksum on https://nodejs.org/dist/ (open the folder for your version and read `SHASUMS256.txt`):

```
shasum -a 256 ~/Downloads/node-v22.*-darwin-arm64.tar.gz
```

The two values must match exactly. If they do not, delete the file and download again.

3. Extract it to `~/.local/node`:

```
mkdir -p ~/.local/node
tar -xzf ~/Downloads/node-v22.*-darwin-arm64.tar.gz -C ~/.local/node --strip-components=1
```

4. Build the app:

```
cd frontend
PATH="$HOME/.local/node/bin:$PATH" NODE_OPTIONS=--use-system-ca npm ci
PATH="$HOME/.local/node/bin:$PATH" NODE_OPTIONS=--use-system-ca npm run build
cd ..
```

`--use-system-ca` makes Node trust the certificates in the Mac's keychain. This is needed behind a corporate proxy, which re-signs web traffic. Never turn TLS checking off to get around errors.

## 3. Tailscale

1. On the Mac, install Tailscale from the Mac App Store or from https://tailscale.com/download. This may ask for an admin password. (`brew install --cask tailscale` works only if Homebrew is writable.)
2. On the iPhone, install Tailscale from the App Store. Sign in to the same account on both devices.
3. In the Tailscale admin console (https://login.tailscale.com/admin/dns), turn on MagicDNS and HTTPS certificates.
4. Open the Tailscale app on the Mac and make sure you are signed in. The menu-bar icon should show "Connected". Do this before the next command, or it will fail.
5. The App Store and .pkg versions of Tailscale do not put `tailscale` on your PATH (you would get "command not found"), so use the full path:

```
/Applications/Tailscale.app/Contents/MacOS/Tailscale serve --bg 8000
```

Optional shortcut for this Terminal window: `alias tailscale=/Applications/Tailscale.app/Contents/MacOS/Tailscale`

6. To see the URL, run:

```
/Applications/Tailscale.app/Contents/MacOS/Tailscale serve status
```

It is of the form `https://<mac>.<tailnet>.ts.net`. You will use it below as the "ts URL".

### 3b. Without admin rights: user-only Tailscale

On a managed Mac where the Tailscale app can't be installed, build Tailscale into your home folder. It runs in "userspace networking" mode, with no system VPN and no admin password. Check that your IT policy allows it first.

1. Install Go into `~/.local/go`: download the darwin-arm64 archive from https://go.dev/dl/, check its SHA-256 against the value on that page, and unpack it with `tar -C ~/.local -xzf go*.tar.gz`.
2. Build Tailscale:
   `GOPATH=~/.local/gopath GOBIN=~/.local/bin ~/.local/go/bin/go install tailscale.com/cmd/tailscale@latest tailscale.com/cmd/tailscaled@latest`
3. Start it at login: run `scripts/install-tailscale-agent.sh`, then `launchctl load ~/Library/LaunchAgents/com.jobapp.tailscaled.plist`.
4. Sign the Mac in, then turn on the private link:
   ```
   T="$HOME/.local/bin/tailscale --socket=$HOME/.local/state/tailscale/tailscaled.sock"
   $T up --hostname=jobapp-mac      # open the printed link and approve the Mac
   $T serve --bg 8000
   ```
   The serve setting is saved, so it comes back by itself after a restart.

## 4. Google Cloud (sign-in)

1. At https://console.cloud.google.com, create a project.
2. Open APIs & Services, then OAuth consent screen. Choose user type **External** and fill in the app name and your email.
3. The consent screen can stay in **Testing** with your own Google account added under **Test users**; that works for sign-in. Publishing is optional. In Testing mode (and after publishing) Google shows a "Google hasn't verified this app" warning, including for test users. Click **Advanced**, then **Go to <app name> (unsafe)**. That is safe because it is your own app. Sign-in itself keeps no Google refresh token: it only confirms your identity and then uses its own session cookie, so if sign-in ever fails, sign in again. The optional Gmail connection (section 4b) is the one place the app stores a Google refresh token (in the Keychain), and Testing mode expires that one after 7 days.
4. Open Credentials, then Create credentials, then OAuth client ID. Type: **Web application**. Leave **Authorised JavaScript origins** empty. Under **Authorised redirect URIs** add `<ts URL>/auth/callback`, and for testing on this Mac also `http://127.0.0.1:8000/auth/callback`. When testing locally, `JOBAPP_PUBLIC_BASE_URL` must be `http://127.0.0.1:8000` (the default) so the redirect URI matches.
5. Note the Client ID and Client secret.

### 4b. Gmail (reads Workday verification emails)

The app can read your Gmail, read-only, to pick up the verification link Workday emails when it creates an account for you.

1. In Google Cloud, open APIs & Services, then Library, and enable the **Gmail API**.
2. Open OAuth consent screen, then Data access, and add the `https://www.googleapis.com/auth/gmail.readonly` scope. Testing mode with your own account as a test user is fine.
3. Under Credentials, add `<ts URL>/auth/gmail/callback` (and `http://127.0.0.1:8000/auth/gmail/callback` for the Mac) to the OAuth client's **Authorised redirect URIs**.
4. On the phone: More, then Connections, then **Connect Gmail**, and approve read-only access.

In Testing mode Google expires Gmail access after 7 days; the app then shows **Connect Gmail** again and you repeat step 4.

## 5. Secrets

Each command asks for the value without showing it, and saves it in the Mac keychain.

```
scripts/set-secret.sh google_client_secret
scripts/set-secret.sh session_secret
```

For the first, paste the Google Client secret. For the second, paste the output of `openssl rand -hex 32` (run that in a separate Terminal tab and copy it).

## 6. Log in to Naukri

Do this before starting the service. Naukri's Chrome profile can be open in only one Chrome at a time, so the login window cannot open while the service is running.

```
.venv/bin/python -m jobapp.portals.naukri.login
```

A Chrome window opens. Log in to Naukri yourself, including any OTP. The window closes when it sees you are logged in.

## 7. Install and start the background service

```
scripts/install-agent.sh you@gmail.com https://<mac>.<tailnet>.ts.net <google-client-id>
```

The script writes `~/Library/LaunchAgents/com.jobapp.server.plist` and prints a `launchctl load ...` command. If you are re-installing, unload it first, because a loaded agent does not pick up a changed plist:

```
launchctl unload ~/Library/LaunchAgents/com.jobapp.server.plist
```

Then run the printed load command to start the service. It then starts at every login and restarts if it stops.

Check the logs:

```
tail -f data/logs/server-$(date +%F).log   # one file a day, kept 14 days
```

To stop it:

```
launchctl unload ~/Library/LaunchAgents/com.jobapp.server.plist
```

### Logging in to Naukri again later

The service keeps Naukri's Chrome profile open, so stop it while you log in:

1. Stop the service: `launchctl unload ~/Library/LaunchAgents/com.jobapp.server.plist`
2. Log in: `.venv/bin/python -m jobapp.portals.naukri.login` (as in step 6).
3. Start the service: `launchctl load ~/Library/LaunchAgents/com.jobapp.server.plist`
4. On the phone, tap "I've logged in again" under More, then Connections.

## 8. iPhone

Open the ts URL in Safari and sign in with Google (use the same account as the owner email). Then tap Share, then Add to Home Screen.

## 9. Mac settings

- System Settings, then Energy (or Battery, then Options): turn on "Prevent automatic sleeping when the display is off".
- Keep the Mac plugged in.
- Allow the Chrome windows the app opens to stay open; do not quit them.

## 10. Troubleshooting

- **Naukri shows "Log in to Naukri on the Mac":** the Naukri session expired. Follow "Logging in to Naukri again later" in step 7: stop the service, log in, start the service, then tap "I've logged in again" on the phone. If the login window fails to open or closes at once, the service is probably still running; stop it first.
- **Sign-in shows a certificate error (`CERTIFICATE_VERIFY_FAILED`):** the Mac's keychain does not trust the network's certificate. Re-run `~/Library/Python/3.13/bin/uv sync` so the `truststore` package is installed, and check the company certificate is in Keychain Access under System. Do not turn TLS checking off.
- **The app shows "Can't reach the Mac":** check that the service is running (`launchctl list | grep jobapp`, and the logs in step 7), that the Mac is awake, and that Tailscale is running on both the Mac and the iPhone.
