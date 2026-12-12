# Installer tests

- `test_install.sh` (run by `tests/run_all.sh`, about 20 s, no network, no root): runs `install.sh` with a throwaway
  HOME, a stub package manager and sudo, a fake OpenCode package pinned by its own lock line, and fake model servers
  (`fake_openai_server.py`). Covers: dry run changes nothing; nothing installed without a yes (no terminal = no);
  `--yes`; checksum refusal; second run changes nothing; damaged OpenCode and a moved toolkit repaired; llama.cpp,
  vLLM, Ollama, key-protected and missing servers; tool calls that come back as text or are refused; organism
  created in turtle mode with the endpoint as default; macOS refused; the `curl | bash` form; an interactive run
  answered on a terminal.
- `distro_check.sh [debian ubuntu fedora archlinux]` (by hand; needs network and user namespaces, no root): runs the
  installer on fresh Debian 12, Ubuntu 24.04, Fedora 44 and Arch root filesystems, the way `curl | bash` runs it,
  with real packages and the real OpenCode download. See the header for the few adjustments a namespace with only
  one user id needs.

Not covered by either: a real `sudo` password prompt (stubbed), macOS (refused), WSL and systemd services (the
service step is offered, not exercised), distributions without apt, dnf or pacman.
