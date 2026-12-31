# Shell confinement (v3, Phase 1 AFFORD)

Mechanism: **bubblewrap 0.11.1** (`/usr/bin/bwrap`, verified present on
Fortress), invoked by `gateway.run_shell_confined` for every gateway
`shell` action, and by the identical branch in `loop.execute_tool`
(v1 path — flagged in the lane report as the one loop.py edit).

Inside the sandbox:
- the run home is bound read-write at its real path and is the cwd
  (home includes `commons/`, so ticket data and the artifact path are
  reachable — the oracle's one-call AGNEWS-1 completion runs inside);
- read-only binds of the execution necessities: /usr, /bin, /sbin,
  /lib, /lib64, /etc; a fresh /proc and /dev;
- /tmp is a private tmpfs that vanishes when the call ends;
- environment is scrubbed (`--clearenv`; only PATH, HOME, LANG, TERM
  are set); new session, die-with-parent; 120 s timeout and the
  standard result caps are unchanged.

Proven by probe (oracle gate, this lane): reading a path outside home
(e.g. the src3 tree) fails — the path does not exist inside; writing
/tmp/<probe> succeeds inside but the file does NOT exist on the host
afterwards; writing inside home works; `python3` heredocs work.

Limits, stated honestly:
- Network is NOT unshared: the opening prompt grants the shell
  internet access, and bwrap is not asked to `--unshare-net`.
  Confinement here is filesystem + environment, not egress.
- /etc is bound read-only (resolver/SSL/timezone data are needed by
  python3 and curl); a shell can therefore READ ordinary world-readable
  /etc files. It cannot read any other host path: no other host
  directory is bound, including /scratch and other harness trees.
- Same UID: this is a mount/namespace confinement, not a uid change;
  it does not defend against a kernel/bwrap escape, and signals/ptrace
  between same-uid host processes are out of scope.
- If bwrap is missing, the shell REFUSES (exit-127 result string)
  rather than running unconfined.
