# JobiFy for Mac

[![Installers](https://github.com/As-anonymus/JobiFy/actions/workflows/installers.yml/badge.svg?branch=installers)](https://github.com/As-anonymus/JobiFy/actions/workflows/installers.yml)

[![Watch the JobiFy film (41 seconds)](https://github.com/As-anonymus/JobiFy/raw/main/docs/media/jobify-film.jpg)](https://cdn.jsdelivr.net/gh/As-anonymus/JobiFy@89ebf96/docs/media/jobify-film.mp4)

JobiFy is your own job-search assistant. It finds jobs that match what you want, lets you approve them, fills in the
applications in your own Chrome and tracks what happens next. It runs on your computer, not on a website.

**[Download JobiFy.dmg](https://github.com/As-anonymus/JobiFy/releases/download/installer/JobiFy.dmg)** · [all downloads](https://github.com/As-anonymus/JobiFy/releases/tag/installer) · [Windows version](https://github.com/As-anonymus/JobiFy/tree/installers-windows)

## Install

1. Install [Google Chrome](https://www.google.com/chrome/) if you don't have it.
2. Download **[JobiFy.dmg](https://github.com/As-anonymus/JobiFy/releases/download/installer/JobiFy.dmg)**, open it and drag **JobiFy** to **Applications**.
3. Open JobiFy. The first time, macOS says it can't check the app: close the message, open **System Settings ›
   Privacy & Security**, scroll down and click **Open Anyway**.
4. Your browser opens JobiFy. Choose a PIN and follow the setup page.

Needs a Mac with Apple Silicon (M1 or newer) and macOS 12 or newer.

The warning appears because the app isn't signed with a paid developer certificate yet. Download it only from this page.

## Set up

The setup page asks for:

- your **name, email and a PIN** (6 to 12 digits)
- your **resume** as a PDF, sent to companies exactly as it is
- **what jobs you want**, and your sign-in to the job sites you use
- **Gmail**, if you like, with an app password: for verification codes, replies and recruiter emails

No Terminal and no Google Cloud project.

## Good to know

- **Your data** is in `~/Library/Application Support/JobiFy`. Passwords and keys are in the macOS Keychain.
- **JobiFy keeps running when you close the browser tab.** Its icon in the menu bar shows that,
  and has Open, Pause, Start when I sign in, Update and Quit.
- **Update:** choose Update in the icon's menu. Your data is backed up first, and if the new version doesn't start, the
  previous one comes back.
- **Remove:** Quit JobiFy and move it from Applications to the Trash. Your data folder stays until you delete it.
- **Forgot your PIN?** Quit JobiFy, delete `account.json` in the data folder and open JobiFy again.
- JobiFy never solves CAPTCHAs and never guesses an answer: it stops and asks you.
- Automated applying may be against a job site's terms (LinkedIn, for example). You use it at your own risk.

## For developers

This branch is never merged into `main`; new features from `main` are merged into it. Every push to this branch builds the Mac and the Windows app, installs and starts both, and only then replaces the
files on the download page.

```bash
uv sync --group package
cd frontend && npm ci && npm run build && cd ..
uv run python packaging/build.py     # dist/JobiFy.dmg
python packaging/check.py            # starts the packaged app and checks it
```

To run JobiFy from the code instead, see the [main branch](https://github.com/As-anonymus/JobiFy).

## License

[MIT](LICENSE)
