# Outreach sender: network isolation and connection recovery (design proposal)

Status: **proposal only.** Nothing here is deployed, and nothing on `unlxck-staging` has been
changed. It does not touch `~/unlxck-instagram` (worker.py, discovery.py), the shared-halt
patch, or the UNLXCK backend. Each phase below needs Vital's approval before it goes to the VPS.

## Why this is needed (what the current code does)

Checked against `outreach/` on this branch and the pinned `instagrapi==3.2.19`:

1. **Instagram requests have no timeout.** instagrapi 3.2.19 uses its `curl` private transport
   by default. `private_request` passes no timeout, and curl_cffi treats `timeout=None` as
   "wait forever" (`curl_cffi/requests/utils.py`: `if timeout is None: timeout = 0  # indefinitely`).
   A half-open connection (e.g. after a VPS network blip) can hang the sender **while it holds
   `account.lock`**, which also stops the follow/unfollow worker and discovery from taking turns.
   This is the most important finding.
2. **A network outage halts the whole account.** `Runner.failure` counts transient errors and,
   after 3 in a row (`transient_halt_after`), writes the shared `account.halt`. Ticks are 5 min
   apart, so ~15 min of VPS network trouble stops the sender, worker and discovery until a person
   runs `resume`, even though nothing is wrong with the account.
3. **Uncertain sends are only reconciled at container start.** A send that times out becomes
   `uncertain` (correctly never resent), but `reconcile` only runs when the loop starts, so the
   prospect stays blocked until the next restart.
4. **Notion network errors are not retried.** `tools/sync_notion_followups.request` retries HTTP
   429/5xx but not `URLError`/socket timeouts. The loop survives (it catches and sleeps 5 min), so
   this is cosmetic, but it shows up as `error:` lines rather than a clear "offline" state.
5. **SIGTERM (compose restart/stop) kills the process mid-request.** The journal turns that row
   into `uncertain` on the next start, which is safe but avoidable.

What already works and is kept: the reserve → send → verify journal, "uncertain is never
resent", `restart: unless-stopped`, no published ports, non-root user, log rotation.

No duplicate-send risk was found in the transport: the curl adapter is created with
`max_retries=0` and maps partial transfers to `ConnectionError`, so a dropped `direct_send` is
never retried at the HTTP layer. The design keeps it that way (no retry is added to any POST).

## Phase 1: container network isolation (compose only, no host changes)

Changes to `outreach/compose.yaml`:

```yaml
services:
  sender:
    # ...existing keys unchanged...
    networks: [outreach]
    read_only: true                     # code and OS are immutable; only /data, /shared, /tmp are writable
    tmpfs: ["/tmp:size=16m"]
    environment: {PYTHONDONTWRITEBYTECODE: "1"}
    cap_drop: [ALL]
    security_opt: ["no-new-privileges:true"]
    pids_limit: 128
    mem_limit: 384m                      # if the host runs short, this is killed before the backend
    cpus: 0.5
    stop_grace_period: 90s               # longer than one Instagram request (see Phase 2)
    healthcheck:
      test: ["CMD", "python", "-m", "outreach.run", "health"]
      interval: 2m
      timeout: 10s
      retries: 3
      start_period: 2m

networks:
  outreach:
    name: unlxck-outreach
    driver: bridge
    enable_ipv6: false                   # one stable IPv4 egress for the account, same as the worker
    driver_opts:
      com.docker.network.bridge.name: br-outreach        # stable name for the optional Phase 3 firewall
      com.docker.network.bridge.enable_icc: "false"      # no container-to-container traffic on it
    ipam:
      config: [{subnet: 172.30.250.0/28}]                # confirm unused with `docker network ls` first
```

What this gives:

- The sender is on its **own bridge**. It is not attached to the `unlxck-instagram` or
  `unlxck-backend` networks, so it cannot resolve or reach those containers by name, and they
  cannot reach it. No ports are published (unchanged).
- The only things it shares with the Instagram jobs are the two files in `/shared`
  (`account.halt`, `account.lock`), as today.
- Read-only root filesystem, no Linux capabilities, no privilege escalation, and resource caps,
  so a bug or a compromised dependency cannot modify the image, fork-bomb, or starve the backend.
- IPv4 only, so Instagram always sees the VPS's IPv4 address, not a mix of v4 and v6.

Limit of Phase 1: Docker bridges still allow outbound traffic to the host's other bridges and to
any port published on the host. Phase 3 closes that if wanted.

## Phase 2: automatic connection recovery (code in `outreach/`)

Small, testable changes. No new dependencies, nothing in `tools/` or `~/unlxck-instagram` changes.

1. **Timeouts on every Instagram request.** In `Instagram.__init__`, wrap `client.private.request`
   and `client.public.request` so a missing timeout defaults to `(10, 45)` (connect 10 s, then a
   45 s budget). A hung request now fails within ~55 s with a `requests` `Timeout` (instagrapi
   does not wrap it), which `account.classify` already treats as transient, and the account lock
   is released. A test will pin this mapping. `stop_grace_period: 90s`
   is set above this.
2. **Tell "our network is down" apart from "Instagram is refusing us".** New
   `outreach/netcheck.py` with `online()`: DNS lookup plus a plain TCP connect to port 443 of
   `i.instagram.com` and `api.notion.com`, 5 s each. It sends no HTTP request and no account
   data, so it is not Instagram activity. When a transient error happens:
   - probe **fails** → the VPS is offline. Enter `offline` state, **do not** count it toward
     the halt streak, and back off 1, 2, 4, 8, then every 15 min, probing before each attempt.
     No Instagram or Notion calls while offline. One log line when it goes offline, one when it
     comes back.
   - probe **succeeds** → the network is fine but Instagram dropped us. This counts toward the
     existing streak, and 3 in a row still write the shared halt, as approved.
   Notion `URLError`/timeouts in the loop go through the same probe, so a Notion-only outage also
   backs off quietly instead of logging an error every 5 min.
3. **Clean reconnect.** On the offline → online transition: rebuild instagrapi's private HTTP
   adapter (drops any dead pooled HTTP/2 connection; the session cookies and device stay the same,
   no new login), reset the transient streak, then run `reconcile` on `uncertain`/`api_accepted`
   rows **before** any new send. Reconcile only reads the thread; it still never resends.
   Reconcile also runs once an hour while there are open uncertain rows, not only at start.
4. **Graceful stop.** A SIGTERM handler sets a flag; the loop finishes the current step (bounded
   by the timeout above) and exits between ticks, so `docker compose restart` no longer creates
   `uncertain` rows.
5. **Health and status.** The loop writes `data/heartbeat.json` (`{at, state, offline_since,
   next_probe_at}`) each iteration. `python -m outreach.run health` exits non-zero if the heartbeat
   is older than 20 min (max sleep is 15 min); `status` prints the network state. Docker marks the
   container `unhealthy` for visibility; it does not auto-restart (that would need an extra
   "autoheal" container, not proposed).

What happens in common cases after Phase 2:

| Event | Today | After |
|---|---|---|
| VPS loses network for 30 min | 3 transient failures → shared halt; worker and discovery stop until manual `resume` | Sender backs off, no halt; resumes within 15 min of the network returning; reconciles first |
| Connection drops during `direct_send` | Row `uncertain`, prospect blocked until next container start | Row `uncertain`; reconciled on reconnect; verified if Instagram shows it, else stays blocked for a person |
| Half-open TCP connection | Request can hang forever holding `account.lock` | Fails within ~55 s, lock released |
| Instagram resets our connections while the network is fine | 3 in a row → shared halt | Same (unchanged on purpose) |
| Container crash / host reboot | `restart: unless-stopped` | Same, plus reconcile before first send |
| `docker compose restart` | Can interrupt a send → `uncertain` | Finishes the step, then exits |

Tests to add in `tests/test_outreach.py` (fakes only, no network): offline probe does not raise
the streak or halt; online + 3 transients still halts; backoff sequence and cap; reconnect runs
reconcile before the next send and never resends; default timeout is injected and an explicit
one is kept; SIGTERM exits between ticks; health fails on a stale heartbeat. Plus a manual check
in a dry run on the VPS: `docker network disconnect unlxck-outreach unlxck-outreach-sender-1`,
watch it go offline and back after reconnecting (dry run, so no Instagram account traffic).

## Phase 3 (optional): host egress firewall (needs sudo on the VPS)

Only if Vital wants the sender unable to reach anything except the public internet. A small
script installs rules in Docker's `DOCKER-USER` chain (which Docker never flushes) and `INPUT`,
keyed on the bridge name, plus a systemd unit to re-apply them at boot:

```sh
# traffic from the outreach bridge to other containers / private networks / cloud metadata
iptables -I DOCKER-USER -i br-outreach -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN
iptables -A DOCKER-USER -i br-outreach -d 10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,169.254.0.0/16,100.64.0.0/10 -j DROP
iptables -A DOCKER-USER -i br-outreach -p tcp --dport 443 -j RETURN
iptables -A DOCKER-USER -i br-outreach -j DROP            # no port 80, 25, etc.
# traffic from the outreach bridge to services on the host itself (SSH, anything bound to the host)
iptables -I INPUT -i br-outreach -j DROP
```

DNS keeps working because Docker's embedded resolver forwards from the host namespace. Before
applying, check read-only whether the host uses ufw or nftables (`sudo ufw status`,
`sudo nft list ruleset | head`) so the rules don't conflict, and whether `unlxck-deploy` has sudo
at all (still unknown). A domain allowlist (only Instagram and Notion) would need an egress proxy
container; not proposed, because Instagram's hosts and IPs change often and it adds a component
that can fail.

## Rollout and rollback

1. Approve the design (this PR).
2. Phase 2 code + tests built offline on this branch, then Phase 1 compose changes. Dry-run on the
   VPS test copy `~/unlxck-outreach` only, including the disconnect test. No sends.
3. Phase 3 only if approved and sudo is available.

Rollback: Phase 1 and 2 are reverted by redeploying the previous `compose.yaml` and image tag
(`docker compose down && docker compose up -d`; the `unlxck-outreach` network is removed with it).
Phase 3: `iptables -D` the same rules and disable the unit. None of this touches the
`unlxck-instagram` or backend containers.

Not in scope: the existing worker.py and discovery.py probably have the same no-timeout issue
(same library family). Worth checking as a separate task after the shared-halt patch lands.

## Home exit node and fail-closed egress (implemented)

Vital's requirement: DMs and logins leave from his home IP, 24/7, without his laptop, and never
from the VPS IP.

- The sender (and login) sit on `unlxck-outreach-internal`, a Docker `internal` network with no
  route out. Their only way out is the `egress` container on port 8888.
- `OUTREACH_PROXY=http://egress:8888` is the one route setting: the browser launch
  (`proxy`), the network probe (HTTP CONNECT through it), the egress-IP check (urllib through
  it) and Notion (`HTTPS_PROXY`) all use it. A browser started without it has no route at all.
- `egress-home`: Tailscale in userspace mode, exit node = the home Raspberry Pi, HTTP proxy on
  8888. No host changes, no `/dev/net/tun`, no extra capabilities. `egress-test`: a tinyproxy
  stand-in (leaves from the VPS IP) for tests before the Pi exists.
- Proxy, exit node or home internet down: the CONNECT probe fails, the sender is `offline`,
  backs off (1, 2, 4, 8, then 15 min), never counts it toward the shared halt, and reconciles
  uncertain sends before its first tick back. Set `blocked_egress = ["<VPS IP>"]` once the Pi
  is live: the hourly egress check then also fails closed if traffic ever leaves from the VPS.
- Home IP changes are fine: Tailscale reconnects by itself, and the egress check logs the new IP.
- WebRTC is limited to proxied traffic (`--force-webrtc-ip-handling-policy=disable_non_proxied_udp`).
- Still to prove on the real Pi: that Tailscale's userspace HTTP proxy honours `--exit-node`.
