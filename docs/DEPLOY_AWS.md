# Running TraceForge on an AWS free-plan server

This sets TraceForge up at **https://portal.swaroopchand.in** on one small AWS EC2 server
(a `t3.micro`, 1 GB of memory) in **Sydney (`ap-southeast-2`)**, with free HTTPS certificates
from Let's Encrypt. Nothing here has been created in AWS: every step in AWS and at the domain's
DNS provider is yours to do. The stack itself was test-run with these exact files and scripts
(build, first deploy, upgrade with backup, restore, HTTPS redirect) before this guide was written.

Your other sites are not touched: `swaroopchand.in` and `app.swaroopchand.in` keep their own
DNS records. You only **add** one record for `portal`.

## 1. Before you start: the AWS Free plan

Your account is on AWS's **Free plan** (accounts made after 15 July 2025):

- You get USD 100 in credits at sign-up and can earn up to USD 100 more. Server time, disk and
  the public IP address are paid from those credits. While you stay on the Free plan, AWS does
  **not** charge your card.
- The Free plan ends **six months after you opened the account, or when the credits run out,
  whichever comes first**. AWS then suspends the account and the server stops being reachable.
  If you don't upgrade to a paid plan within 90 days, AWS erases the account and everything in
  it. So keep your own copy of the backups (step 7) and of the secrets file.
- Free-plan accounts can only use some instance types. `t3.micro`, `t3.small`, `t4g.micro`,
  `t4g.small`, `c7i-flex.large` and `m7i-flex.large` are among those AWS lists as eligible. In
  the launch screen, AWS marks them "Free tier eligible".
- Your account sits under an AWS Organizations policy. Such a policy can block some regions,
  services or instance types. If a step below fails with "not authorized" or "explicit deny",
  that policy is the reason, and whoever manages the organization has to allow it.

What this setup uses from the credits, roughly, at Sydney on-demand prices (checked December 2026;
AWS's own pricing pages are the final word):

| Item | Rate | Per month |
|---|---|---|
| `t3.micro` server, running all the time | about USD 0.0132 per hour | about USD 9.60 |
| 20 GB `gp3` disk | about USD 0.096 per GB-month | about USD 1.90 |
| One public IPv4 address (Elastic IP) | USD 0.005 per hour | about USD 3.65 |
| **Total** | | **about USD 15** |

So USD 100 of credits lasts roughly six months, which matches the Free plan's own limit.
A `t3.small` (2 GB) roughly doubles the server line (about USD 25 a month in total) and would
use up USD 100 in about four months. The 1 GB `t3.micro` is enough with the settings below.

**Region.** Sydney is what you chose. Mumbai (`ap-south-1`) would be closer to users in India
and quicker to load there; every step below works the same in Mumbai if you prefer it.

## 2. Why a 1 GB server is enough

The normal production stack runs the API, two separate worker processes and a database tuned
for 4 GB. On a 1 GB server `TRACEFORGE_SERVER_SIZE=small` switches to
`deploy/docker-compose.small.yml`:

- the workflow worker runs inside the API process, and runs one step at a time;
- PostgreSQL uses 64 MB of shared memory and at most 40 connections;
- `deploy/aws/setup-server.sh` adds 2 GB of swap as a safety margin.

Measured with the real app: the API with its worker used about 180 MB idle and 210 MB at most
under a load test (10 parallel clients, 4 workflow runs); PostgreSQL about 70 MB; Caddy and
the dashboard about 20 MB together. That leaves room for Ubuntu and Docker. Building the
dashboard needs about 720 MB for a short time, which the swap covers.

What you give up on the small server:

- Workflow runs queue and run one at a time instead of several in parallel.
- Video rendering (ffmpeg) works but is slow, and may use swap.
- No local model: Ollama needs several GB of memory, so it is not run here. The labelled demo
  model is on and paid model calls stay off, as before. You can add an API key later in the
  app's settings and turn paid calls on yourself.
- The optional monitoring stack (Jaeger, Prometheus) is too big for 1 GB; leave it off.

## 3. Launch the server (AWS console)

Sign in to the AWS console and switch the region (top right) to **Asia Pacific (Sydney)
ap-southeast-2**. Then **EC2 → Instances → Launch instances**:

| Setting | Choose |
|---|---|
| Name | `traceforge-portal` |
| Image (AMI) | **Ubuntu Server 24.04 LTS**, 64-bit (x86) |
| Instance type | **t3.micro** |
| Key pair | **Create new key pair**: name `traceforge-portal`, type ED25519, format `.pem`. Your browser downloads it; keep it private and never share it. |
| Network settings → Edit | Create a security group named `traceforge-portal` with the rules below |
| Configure storage | **20 GiB, gp3** |
| Advanced details → Credit specification | **Standard** (not Unlimited) |

Security group inbound rules:

| Type | Port | Source | Why |
|---|---|---|---|
| SSH | 22 (TCP) | **My IP** | so only your computer can log in |
| HTTP | 80 (TCP) | Anywhere (0.0.0.0/0 and ::/0) | Let's Encrypt checks and the redirect to HTTPS |
| HTTPS | 443 (TCP) | Anywhere (0.0.0.0/0 and ::/0) | the site |
| Custom UDP | 443 (UDP) | Anywhere (0.0.0.0/0 and ::/0) | optional, faster HTTP/3 |

Leave outbound rules as they are (all allowed). Your home IP address can change; if SSH stops
working later, edit the SSH rule and pick **My IP** again.

"Standard" credit specification matters: a `t3` server in "Unlimited" mode keeps running fast
when it runs out of CPU credits and bills the extra, which would eat into your credits.

## 4. Give the server a fixed address (Elastic IP)

**EC2 → Elastic IPs → Allocate Elastic IP address** (Sydney), then **Actions → Associate
Elastic IP address** and pick the `traceforge-portal` instance. Note the address, for example
`3.25.x.x`; it is used for DNS below.

Without it, the server's address changes every time it is stopped and started, and the site
would break until DNS was changed. The Elastic IP costs the same USD 0.005 per hour as any
public address while it is attached to a running server, and it **keeps costing while the
server is stopped**. If you delete the server, release the Elastic IP too.

## 5. Add the DNS record for portal.swaroopchand.in

At the company where the DNS for `swaroopchand.in` is managed (your registrar, or Cloudflare,
Vercel, Route 53 and so on), **add** one record. Change nothing else.

| Type | Name / Host | Value | TTL |
|---|---|---|---|
| `A` | `portal` | your Elastic IP, for example `3.25.x.x` | 300 (or Auto) |

- Some providers want the full name `portal.swaroopchand.in` instead of `portal`; the result is
  the same.
- Leave the records for `@` (`swaroopchand.in`), `www` and `app` exactly as they are.
- If the DNS is on Cloudflare, set this record's proxy status to **DNS only** (grey cloud), so
  the server gets its own certificate directly.
- If the domain has a `CAA` record, it must allow `letsencrypt.org`. Most domains have none.

Check it from your computer after a few minutes: `nslookup portal.swaroopchand.in` should
answer with the Elastic IP. Do this before step 6, so the certificate can be issued at once.
(If DNS is late, Caddy keeps retrying on its own and the site works once DNS is right.)

## 6. Install and start TraceForge (on the server)

From your computer, in the folder where the key was downloaded:

```bash
chmod 400 traceforge-portal.pem
ssh -i traceforge-portal.pem ubuntu@<ELASTIC_IP>
```

Then on the server:

```bash
git clone https://github.com/swaroopchandrashekar13/agent-platform.git
cd agent-platform
git checkout deploy-portal-aws          # this branch, until the pull requests are merged

sudo deploy/aws/setup-server.sh         # swap, Docker, automatic security updates
exit                                    # log out once so the docker group applies
```

Log in again with the same `ssh` command, then:

```bash
cd agent-platform
deploy/aws/make-env.sh portal.swaroopchand.in   # writes deploy/.env.production with new random secrets
deploy/deploy.sh v0.6.0 --build                 # builds the images here and starts everything
```

`make-env.sh` creates the passwords and keys on the server itself, so they never pass through
email, chat or GitHub. The first `deploy.sh` builds both images on the 1 GB server, which takes
a while; later builds reuse most of the work. It ends with `v0.6.0 is ready`, or prints the logs
and stops if something is wrong.

Then open **https://portal.swaroopchand.in**, create your account (the first account becomes the
admin), and close sign-up so nobody else can register:

```bash
sed -i 's/^TRACEFORGE_ALLOW_REGISTRATION=true/TRACEFORGE_ALLOW_REGISTRATION=false/' deploy/.env.production
deploy/deploy.sh v0.6.0 --build
```

On this server always pass `--build`: the images are built here, not downloaded from a registry.

## 7. Backups, updates and keeping the secrets

- `deploy/deploy.sh` backs up the database and media before every upgrade. For a backup at any
  time: `deploy/backup.sh`. Backups are in `deploy/backups/` on the server.
- Copy them off the server now and then, from your computer:
  `scp -r -i traceforge-portal.pem ubuntu@<ELASTIC_IP>:agent-platform/deploy/backups ./traceforge-backups`
  This matters on the Free plan: when the plan ends, the server and its disk go with it.
- Keep a private copy of `deploy/.env.production` too (same `scp`, file
  `agent-platform/deploy/.env.production`). Without `TRACEFORGE_SECRETS_KEY` the secrets saved
  in the app cannot be read back from a backup. Never commit it or paste it anywhere.
- To update: `git pull`, then `deploy/deploy.sh v0.6.1 --build` (any new version name). If the
  new version does not start, the old one is started again. Restoring a backup:
  `deploy/restore.sh backups/<timestamp>` (see OPERATIONS.md).
- Disk: old image layers pile up after many updates. `docker image prune -f` and
  `docker builder prune -f` free the space.

## 8. Things that would cost more

On the Free plan these draw down the credits faster; after an upgrade to a paid plan they would
be billed once the credits are gone:

- an Elastic IP that is not attached to a running server (stopped server, or server deleted
  without releasing the address);
- a second server, a bigger instance type, or "Unlimited" CPU credits;
- extra or bigger disks, and EBS snapshots or AMIs you make (each one is stored and billed);
- data sent out to the internet beyond AWS's 100 GB a month allowance (a personal dashboard
  uses a tiny fraction of that);
- leaving a server running in another region you tried and forgot.

Billing → **Credits** shows what is left, and **Free Tier** shows the days remaining. A budget
alert (Billing → Budgets → "Zero spend budget" or a monthly cost budget) emails you before
anything surprises you.

If `app.swaroopchand.in` or your profile already runs on a server in this same AWS account,
TraceForge still needs its own `t3.micro`: 1 GB has no room for both, and a second server
doubles what you use from the credits. Running both on one `t3.small` (2 GB) is possible but
needs those sites to share Caddy, which this setup does not do.
