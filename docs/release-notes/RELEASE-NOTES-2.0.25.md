# FPV Uhyliant 2.0.25

Test-channel build: the first-run wizard checks ZeroTier first.

- For a group server (own or join) the wizard first checks that ZeroTier works on this PC; if it
  is missing, the station downloads the official installer from ZeroTier's site, checks that it is
  signed by ZeroTier and starts it (Windows asks for permission), or opens ZeroTier's site. The
  wizard continues by itself once ZeroTier works; only then the account details are asked.
- The password is typed twice and can be shown with the eye button.
- A local account has no ZeroTier or network steps.
