# Running JobiFy on Windows

JobiFy runs on Windows 10 or 11 the same way it runs on a Mac: a small server on your PC, used from your phone or
browser. These steps replace the Mac-only parts of the main setup guide. Run every command in **PowerShell**, from
the JobiFy folder unless a step says otherwise.

> Windows support is new. If something fails, keep the newest `data\logs\server-<date>.log` and report what you saw.

## 1. Install the tools

Install these from their official sites, or with `winget` as shown:

```powershell
winget install Python.Python.3.13
winget install Google.Chrome
winget install OpenJS.NodeJS.LTS      # only to build the phone app
winget install Git.Git
```

Close and reopen PowerShell afterwards so the new commands are found.

Optional: **Tailscale** (phone access away from home, `winget install Tailscale.Tailscale`) and **Ollama**
(free local AI, from https://ollama.com/download).

## 2. Get the code and install

```powershell
git clone https://github.com/As-anonymus/JobiFy.git
cd JobiFy
py -3.13 -m pip install --user uv
py -3.13 -m uv sync                     # add --native-tls behind a company proxy
```

Do **not** run `playwright install`: JobiFy drives your installed Chrome.

## 3. Build the phone app

```powershell
cd frontend
npm ci
npm run build
cd ..
```

Behind a company proxy that re-signs web traffic, run `$env:NODE_OPTIONS="--use-system-ca"` first. Never turn
certificate checks off. (The app itself checks HTTPS against Windows' own certificate store.)

## 4. Google sign-in

Same as the main guide (README step 4): a Google Cloud OAuth client of type *Web application* with the redirect
URI `http://127.0.0.1:8000/auth/callback` (and `https://<pc>.<tailnet>.ts.net/auth/callback` with Tailscale), plus
the Gmail API and `/auth/gmail/callback` URIs if you want Gmail.

## 5. Secrets (Windows Credential Manager)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\set-secret.ps1 google_client_secret
powershell -ExecutionPolicy Bypass -File scripts\windows\set-secret.ps1 session_secret
```

Paste the OAuth client secret for the first. For the second, paste the output of:

```powershell
py -3.13 -c "import secrets; print(secrets.token_hex(32))"
```

Secrets go to Windows Credential Manager (under "jobapp"), never to a file. The Apify token, AI key and Gmail
sign-in added later in the app go there too.

## 6. Your resume

Put your resume in `data\resume\` as `resume.pdf` (or as the only PDF there).

## 7. Start it

Quick test run (stop it with Ctrl+C):

```powershell
$env:JOBAPP_OWNER_EMAIL="you@gmail.com"; $env:JOBAPP_GOOGLE_CLIENT_ID="<client-id>"
.venv\Scripts\python.exe -m jobapp serve
```

Open http://127.0.0.1:8000 and sign in with the same Google account.

To run it in the background (starts when you sign in to Windows, restarts if it stops, keeps the PC awake while
it runs, and writes logs to `data\logs`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install-agent.ps1 `
    -OwnerEmail you@gmail.com -GoogleClientId <client-id> `
    -PublicBaseUrl https://<pc>.<tailnet>.ts.net      # leave this out without Tailscale
```

| Task | Command |
|---|---|
| Update | Profile › App updates › **Update & restart** (from 1.10.0). By hand: `git pull; powershell -ExecutionPolicy Bypass -File scripts\windows\update.ps1` |
| Update says "not linked to GitHub" | Tap **Check now** (from 1.13.0). Before 1.13.0, once by hand: `git branch --set-upstream-to=origin/windows-support`, then `git pull` and restart |
| Restart | `powershell -ExecutionPolicy Bypass -File scripts\windows\restart.ps1` |
| Remove the background task | `powershell -ExecutionPolicy Bypass -File scripts\windows\uninstall-agent.ps1` |
| Read the logs | `Get-Content "data\logs\server-$(Get-Date -Format yyyy-MM-dd).log" -Tail 50 -Wait` (one file a day, kept 14 days) |

The settings are kept in `data\server.env` (no secrets in it). Run `install-agent.ps1` again to change them.

## 8. Sign in to the job sites

In the app, tap **Sign in** next to Naukri, LinkedIn or Instahyre (on Home, or under Profile › Job sites). The
site's login page opens in the app's own Chrome window and shows on your phone; type your details and any code
there. It closes by itself once you're in. (No commands needed.)

## 9. Phone access (optional)

Install Tailscale on the PC and the phone and sign in to the same account. In the Tailscale admin console turn on
MagicDNS and HTTPS certificates, then on the PC run:

```powershell
tailscale serve --bg 8000
```

Open `https://<pc>.<tailnet>.ts.net` on the phone, sign in, and add it to the Home Screen.

## 10. Local AI (optional)

One script installs Ollama (it asks first) and downloads the two models the app uses (about 3.6 GB):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup-local-ai.ps1
```

Or install Ollama yourself (`winget install Ollama.Ollama`), switch **Profile › Email & AI › AI writing** to
**Local (this PC)** and tap **Download models**: the app has Ollama fetch them and shows the progress.

## Differences from the Mac

- The app's Chrome windows stay visible on Windows (the Mac hides them). Leave them alone: minimising one can
  freeze a live Take over. Using Chrome normally is fine; the app's windows use their own profiles.
- The PC must stay on and signed in to Windows. JobiFy keeps it from sleeping while it runs, but closing a
  laptop's lid may still sleep it: set "When I close the lid" to "Do nothing" on mains power if you want it to
  keep working.
- Paths use `\` and the Python is `.venv\Scripts\python.exe` (where the Mac guide says `.venv/bin/python`).
