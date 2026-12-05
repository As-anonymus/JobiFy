Scrubbed Naukri invites responses captured by the passive probe on 2026-12-05 (see docs/naukri-invites-notes.md).

- `inbox_list.json`: the inbox list endpoint with 5 invites: regular applied (saje-broadcast); Pro, not applied, with "share the following details" and the address only in the signature; Pro with a Google Form; and two "share your CV/profile to <email>" requests.
- `mail_detail.json`: the single-mail endpoint for one invite (not used by the app, kept for reference).

Recruiter names, emails, phones, photos, profile slugs and all message/user ids were replaced with `<...>` placeholders (inbox `mailId`s are fake 48-hex ids `0101…`, `0202…`; job ids and dates are real, being public posting ids). Messages are cut to 3000 chars. The form link was replaced by `https://forms.gle/EXAMPLEFORM`.
