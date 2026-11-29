# FPV Uhyliant 2.0.24

Test-channel build: installing an update works.

- "Перезапустити зараз" no longer ends with an error window from the update helper
  ("<built-in function kill> returned a result with an exception set"). The helper waited for the
  program to close with a call that on Windows does not check a process but ends it; it now asks
  Windows whether the program is still running.
- Each package carries its own update helper and the running version puts it beside the launcher,
  so a fix to the helper reaches stations with the next update.
- Stations on 2.0.23 or older still have the old helper: install this version once with
  FPV-Uhyliant-Setup-2.0.24.exe from the release page; later updates install from the button.
