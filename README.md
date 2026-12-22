# JobiFy for Windows

[![Installers](https://github.com/As-anonymus/JobiFy/actions/workflows/installers.yml/badge.svg?branch=installers)](https://github.com/As-anonymus/JobiFy/actions/workflows/installers.yml)

[![Watch the JobiFy film (41 seconds)](https://github.com/As-anonymus/JobiFy/raw/main/docs/media/jobify-film.jpg)](https://cdn.jsdelivr.net/gh/As-anonymus/JobiFy@89ebf96/docs/media/jobify-film.mp4)

JobiFy is your own job-search assistant. It finds jobs that match what you want, lets you approve them, fills in the
applications in your own Chrome and tracks what happens next. It runs on your computer, not on a website.

**[Download JobiFy-Setup.exe](https://github.com/As-anonymus/JobiFy/releases/download/installer/JobiFy-Setup.exe)** · [all downloads](https://github.com/As-anonymus/JobiFy/releases/tag/installer) · [Mac version](https://github.com/As-anonymus/JobiFy/tree/installers)

## Install

1. Install [Google Chrome](https://www.google.com/chrome/) if you don't have it.
2. Download **[JobiFy-Setup.exe](https://github.com/As-anonymus/JobiFy/releases/download/installer/JobiFy-Setup.exe)** and run it. No admin password is needed.
3. If Windows shows "Windows protected your PC", click **More info › Run anyway**.
4. Your browser opens JobiFy. Choose a PIN and follow the setup page.

Needs Windows 10 or 11, 64-bit.

The warning appears because the app isn't signed with a paid developer certificate yet. Download it only from this page.

## Set up

The setup page asks for:

- your **name, email and a PIN** (6 to 12 digits)
- your **resume** as a PDF, sent to companies exactly as it is
- **what jobs you want**, and your sign-in to the job sites you use
- **Gmail**, if you like, with an app password: for verification codes, replies and recruiter emails

No Terminal and no Google Cloud project.

## Good to know

- **Your data** is in `%LOCALAPPDATA%\JobiFy`. Passwords and keys are in the Windows Credential Manager.
- **JobiFy keeps running when you close the browser tab.** Its icon by the clock (maybe behind the small arrow) shows that,
  and has Open, Pause, Start when I sign in, Update and Quit.
- **Update:** choose Update in the icon's menu. Your data is backed up first, and if the new version doesn't start, the
  previous one comes back.
- **Remove:** Quit JobiFy, then use Settings › Apps › JobiFy › Uninstall. Your data folder stays until you delete it.
- **Forgot your PIN?** Quit JobiFy, delete `account.json` in the data folder and open JobiFy again.
- JobiFy never solves CAPTCHAs and never guesses an answer: it stops and asks you.
- Automated applying may be against a job site's terms (LinkedIn, for example). You use it at your own risk.

## For developers

This branch is `installers` plus the Windows-only code from `windows-support`.

This branch is never merged into `main`; new features from `main` are merged into it. The pipeline runs when the `installers` branch is pushed and builds the Windows app from this branch, so push this
branch first.

```bash
uv sync --group package
cd frontend && npm ci && npm run build && cd ..
uv run python packaging/build.py     # dist/JobiFy-Setup.exe
python packaging/check.py            # starts the packaged app and checks it
```

To run JobiFy from the code instead, see the [main branch](https://github.com/As-anonymus/JobiFy).

## License

[MIT](LICENSE)
