# Security

llamawatch can run shell commands, control services and containers, and open a
terminal on the machine it runs on. Treat access to the dashboard as access to
that machine.

## Supported versions

Security fixes go into the latest release only. Update with
`pip install --upgrade llamawatch`.

## Reporting a problem

Please do not open a public issue for a security problem. Use GitHub's private
reporting instead: on the repository page open **Security**, then **Report a
vulnerability**. Say what you did, what happened and which version you run.
You will get a reply within a few days.

## How access is controlled

- **No password (the default).** The dashboard answers only to a browser or
  script on the same machine, opened as `localhost` or `127.0.0.1`. Requests
  relayed by a reverse proxy or tunnel are refused. WebSockets and writes are
  accepted only from llamawatch's own page, so another website open in the same
  browser cannot reach it.
- **Password set.** Everything needs a logged-in session. Writes and WebSockets
  from another site, or from another app on a different local port, are refused.
- **Anything reachable from another device needs a password.** There is no
  setting that exposes the terminal or shell actions off the machine without one.

## Past advisories

- **0.6.3** fixed cross-site access to dashboards running without a password
  (cross-site WebSocket, cross-site form post, DNS rebinding). Versions up to
  and including 0.6.2 are affected. See CHANGELOG.md.
