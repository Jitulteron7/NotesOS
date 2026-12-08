# Security policy

## Reporting a vulnerability

Please don't open a public issue. Use GitHub's **Report a vulnerability** button on the repository's Security tab, or email jitulteron9@gmail.com. Include the steps to reproduce it and what an attacker could do. You should hear back within a week.

## Supported versions

Only the latest release gets security fixes while the project is at 0.x.

## What's in scope

- The capture server (`notesos serve`): token checks, the Host check against DNS rebinding, file paths built from request data, upload limits.
- The Chrome extension: what it reads from pages, what it sends and where.
- Leaking API keys, the extension token or service-account files.

## How the server is meant to be run

- By default it listens on `127.0.0.1` only. In Docker, `docker-compose.yml` publishes the port on `127.0.0.1` only.
- Every request except `/health` and `/notes` needs the token from `~/.notesos/token`.
- If you deploy it on a server, put it behind HTTPS (a reverse proxy), list its domain in `allowed_hosts`, and treat the token like a password. It is built for one person, not as a multi-user service.
