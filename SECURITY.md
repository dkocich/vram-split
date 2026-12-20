# Security policy

The app runs as your normal user: it reads `/sys` and `/proc/meminfo`, uses no network, and asks systemd-logind over D-Bus to reboot (logind and polkit decide whether that is allowed).

The one privileged part is `/usr/lib/vram-split/vram-split-helper`, started only through `pkexec` under a polkit action that asks for an administrator password every time (active local sessions only). It writes one sysfs file, the `current_value` of the single graphics-memory setting it finds itself, and only with a value from the firmware's own list. It never touches EFI variables, refuses when a BIOS password is set, never reboots, and uses a fixed sysfs root. The app refuses to run a helper that is not root-owned or is writable by others. Bugs in the helper, the policy or the validation are in scope and high priority.

**Reporting:** please do not open a public issue. Email [info@dkit.cz](mailto:info@dkit.cz) with the version, steps to reproduce and impact. Expect an answer within 7 days. Only the latest release gets fixes.
