# 08. Deployment runbook (AWS)

This is the operator's guide for the production-grade deployment described in D-043 to D-046. Everything here ships in the repository; **you** run the `terraform apply` and the first secrets step, because the repository (and Claude) has no AWS access.

## What you get

| Piece | Choice |
|---|---|
| Where | `ap-south-1` (Mumbai), one `t4g.small` (ARM) instance in its own VPC, Elastic IP, no SSH port (access is Session Manager) |
| Web | Caddy terminates TLS (Let's Encrypt) on `<ip-with-dashes>.sslip.io`; set `domain` later for a real name |
| App | the same container image you test locally, started by Docker Compose, PostgreSQL in a container with its data on a separate encrypted EBS volume |
| Mode | **public demo**: synthetic personas, `LLM_MODE=replay` (no spend), rate-limited. **private pilot**: see below |
| Delivery | GitHub Actions builds, scans and signs the image; a human-approved workflow deploys it **by digest** through SSM; an unhealthy release rolls back by itself |
| Safety nets | nightly verified backups to S3, daily EBS snapshots, tested restore, alarms by email, budget alerts, CloudTrail, GuardDuty |

Rough cost: about 20 to 30 US dollars a month (instance, volumes, Elastic IP, logs, security services). Treat that as an estimate and check the AWS pricing calculator; the budget alert (default 25 USD, gross of credits) will tell you if it is wrong.

## Before you start

You need: an AWS account you may create resources in, the AWS CLI logged in as an administrator (`aws sts get-caller-identity` works), Terraform 1.10 or newer, `jq`, and push access to the GitHub repository. Pick an **alarm email** you read: alarms, budget alerts and security findings go there.

## 1. Create the Terraform state bucket (once)

```bash
cd deploy/terraform/bootstrap
terraform init && terraform apply
terraform output            # prints the bucket name
```

## 2. Create the stack

```bash
cd ../
cp backend.hcl.example backend.hcl            # paste the bucket name from step 1
cp terraform.tfvars.example terraform.tfvars  # set alarm_email; add enable_github_deploy = true
terraform init -backend-config=backend.hcl
terraform plan                                # read it
terraform apply
```

Notes:

- Terraform's variables and state files are git-ignored. Do not commit them.
- If GuardDuty or IAM Access Analyzer already exist in the account, set `enable_security_services = false` (they are one per region).
- If the account already has the GitHub OIDC provider, set `create_github_oidc_provider = false`.
- `terraform output next_steps` prints the remaining steps with your instance id filled in.
- **Confirm the subscription email** AWS sends to the alarm address. Until you do, alarms are silent.

## 3. Put the secrets in place

```bash
deploy/scripts/put-secrets.sh --region ap-south-1
```

This generates `SECRET_KEY` and `POSTGRES_PASSWORD` (kept on later runs) as encrypted SSM parameters. The values never appear in Terraform state, arguments, shell history or output. Public demo mode needs nothing else.

## 4. Let the instance boot

First boot takes about five minutes (packages, Docker, mounting the data volume, the CloudWatch agent). To watch it:

```bash
aws ssm start-session --target "$(terraform output -raw instance_id)"
sudo tail -f /var/log/aushadhi-bootstrap.log
```

## 5. Make the container package public (once)

GitHub creates the package **private** the first time CI pushes it, and the instance pulls without credentials. In GitHub: your profile, Packages, `aushadhi-relay`, Package settings, change visibility to **Public**. (The code is public; the image contains only the code and synthetic data.) Until you do, deploys fail at pull time with an authorization error.

## 6. Connect GitHub to AWS (no stored keys)

In the repository: Settings, Environments, create **`production`**, and:

1. Add yourself as a **required reviewer** (this is the human approval for every deploy). Restrict deployment branches to `main`.
2. Add these environment **variables** (not secrets; none of them is sensitive):
   - `AWS_DEPLOY_ROLE_ARN` = `terraform output github_deploy_role_arn`
   - `AWS_REGION` = `ap-south-1`
   - `AWS_INSTANCE_ID` = `terraform output instance_id`
   - `SITE_ADDRESS` = the host in `terraform output site_url` (without `https://`)

The role can do exactly one thing: send the deploy command to this one instance through SSM, and only for a workflow running in the `production` environment of this repository.

Also turn on: Settings, Code security (Dependabot alerts, secret scanning with push protection), and branch protection on `main` requiring the CI checks.

## 7. First deploy

1. Push to `main`. **CI** runs; when it is green, **Image** builds, scans and signs the image and prints its digest in the run summary.
2. Actions, **Deploy**, Run workflow, paste the full 40-character commit id.
3. Approve it when GitHub asks (as the reviewer). The workflow verifies the image signature, deploys by digest, and finally checks that the public `/health` reports that commit.

The first deploy loads the synthetic scenario into the empty database (`seed_scenario`). Later deploys never touch data.

**A busier demo district (D-062).** `make seed-demo` loads week 31 of the simulated district-year and opens ten cases from its worst shortages, taken to different stages through the real gates (waiting for an approver, approved, in transit, resolved, waiting for the facility to confirm). It prints the `SIMULATED_NOW` to run the API with. The deploy never does this by itself, because it replaces the database content. To move the live demo onto it (D-065), first deploy a build that contains the scripts below, then run this on your machine with your own AWS login:

```bash
deploy/scripts/reseed-demo-remote.sh --instance i-0123456789abcdef0   # asks you to type yes first
```

It (1) backs the database up and reseeds on the host, (2) writes the printed value to the `/aushadhi/prod/app/SIMULATED_NOW` parameter, and (3) re-applies the release so the app restarts with that clock; the site shows the new cases about a minute later. Sign-in grants and the AI call ledger are kept. It works only while `DEMO_MODE` is true: with it false (a private pilot) the seeder refuses, as before. If anything goes wrong, the backup it took first is restored with `restore.sh`. Do it between judging windows, not during one. Prefer the command line? `deploy/scripts/deploy-remote.sh --instance i-... --sha <commit> --image ghcr.io/aloktripathi1/aushadhi-relay@sha256:<digest>` does the same without GitHub (you then skip the human-approval gate yourself, so keep that for emergencies).

### A vercel.app address (D-064)

The repo root holds a `vercel.json` that forwards every request to the AWS server, so the demo can also be reached at a `*.vercel.app` name. Nothing runs on Vercel and nothing is stored there.

1. On vercel.com choose **Add New, Project** and import this repository. Leave the framework as **Other** and keep the defaults (no build command; the output folder `public` is already set in `vercel.json`).
2. Pick the project name you want: the address is `https://<project-name>.vercel.app`. The live one is the project `aushadhi-relay`, at https://aushadhi-relay.vercel.app. Pushes to `main` redeploy it by themselves.
3. Open `https://<project-name>.vercel.app/` and check that the console loads and a demo role signs in.

If the AWS address changes, edit the `destination` in `vercel.json` and push. If you turn on Google sign-in for the Vercel address, add `https://<project-name>.vercel.app/auth/google/callback` to the Google client and set `PUBLIC_BASE_URL` to the same host. The Vercel address works only while the AWS server is running.

## Everyday operations

### Rolling back

A release that is not ready within 90 seconds is rolled back automatically to the previous image, and the failure is shown in the deploy output. To go back deliberately, deploy an older commit that already has a signed image. **The database is not rolled back**: migrations only move forward, so keep schema changes backward compatible for one release, or restore a backup (below) if a migration must be undone.

### Backups and the restore drill

A backup is taken nightly and before every deploy and restore; each is checked with `pg_restore --list` before upload, and the `BackupAgeHours` alarm fires if the last good one is over 30 hours old. **Practise restoring once a month**, because an untested backup is a hope:

```bash
aws s3 ls "s3://$(terraform output -raw backup_bucket)/db/daily/" | tail -3
aws ssm start-session --target <instance id>
sudo aushadhi-restore db/daily/relay-<timestamp>.dump                       # proof only: restores into a scratch database, touches nothing live
sudo aushadhi-restore db/daily/relay-<timestamp>.dump --replace-live-data   # real recovery: takes a safety backup first, stops the app, replaces data, restarts
```

If the instance is lost, the data volume survives (it is not deleted with the instance) and has daily snapshots. If the whole volume is lost, restore the latest dump onto a new stack.

### A public demo that calls the live model (D-066)

By default the public demo replays recorded runs, so it can only show the agents on the recorded scenarios. To let anyone who reports a *new* shortage see the agents work on it live (the owner accepts the model cost), switch on the explicit opt-in. Spend stays capped: `LLM_BUDGET_USD` inside the app, and the OpenRouter key's own limit outside it. At the cap the agents fall back to the rules' standard text and the site keeps working.

```bash
deploy/scripts/put-secrets.sh --openrouter-key        # hidden prompt; the key never goes in chat or a file
P=/aushadhi/prod/app
aws ssm put-parameter --overwrite --type SecureString --name $P/LLM_MODE --value live
aws ssm put-parameter --overwrite --type SecureString --name $P/ALLOW_PUBLIC_LIVE_LLM --value true
aws ssm put-parameter --overwrite --type SecureString --name $P/LLM_BUDGET_USD --value 2.0
# behind the vercel.app address every visitor arrives from the same few addresses, so raise the shared limits:
aws ssm put-parameter --overwrite --type SecureString --name $P/RATE_LIMIT_LOGIN_PER_MINUTE --value 120
aws ssm put-parameter --overwrite --type SecureString --name $P/RATE_LIMIT_WRITE_PER_MINUTE --value 120
aws ssm put-parameter --overwrite --type SecureString --name $P/RATE_LIMIT_PER_MINUTE --value 1200
deploy/scripts/deploy-remote.sh --instance <id> --reconcile
```

Check `GET /health` shows `"mode":"live"` and the console's AI-calls tile counts live calls. To stop spending at once, set `LLM_MODE` back to `replay` (or `ALLOW_PUBLIC_LIVE_LLM` to `false`, which makes the app refuse to start in live mode) and reconcile. Seeded demo cases are created by rules only, so they show "Rules proposed"; the model runs when a visitor reports a shortage.

### Switching to a private pilot

The public demo is deliberately harmless. For a pilot with named people:

```bash
deploy/scripts/put-secrets.sh --demo-password            # a shared sign-in password, 12+ characters
aws ssm put-parameter --overwrite --type SecureString --name /aushadhi/prod/app/DEMO_MODE --value false
# only if you want live model calls (spend is capped by LLM_BUDGET_USD, default 2.0):
deploy/scripts/put-secrets.sh --openrouter-key
aws ssm put-parameter --overwrite --type SecureString --name /aushadhi/prod/app/LLM_MODE --value live
deploy/scripts/deploy-remote.sh --instance <id> --reconcile
```

The app **refuses to start** in production if the combination is unsafe (for example demo mode with a live model but without the explicit opt-in above, or a pilot without a password).

Do **not** simply narrow `web_ingress_cidrs` to your office range: Let's Encrypt must reach ports 80 and 443 from the internet to issue and renew the certificate, so a narrow range works for about two months and then HTTPS breaks. A pilot is protected by the password, the lockout and the rate limits instead; if you need network-level restriction, put the site behind a DNS-01 certificate setup or an ALB first (see the scale-up path).

### Google sign-in (D-051)

Google proves who a person is; an allow-list in the database decides what they may do. Nobody without a grant gets in, whatever Google says. You do this in two passes because the address (`<ip>.sslip.io`) only exists after the first `terraform apply`.

**Pass 1: deploy as normal** (steps in `terraform output next_steps`). The site comes up with the demo personas. Note the redirect URI Terraform prints:

```bash
terraform output -raw google_redirect_uri      # https://13-233-x-x.sslip.io/auth/google/callback
```

**Google Cloud console** (https://console.cloud.google.com, any project you own):

1. *APIs & Services > OAuth consent screen*: user type **External**, app name "Aushadhi Relay", your email as support and developer contact. Scopes: only `openid`, `email`, `profile` (non-sensitive, so no Google verification is needed). Leave **Publishing status = Testing** and add every person who will sign in under **Test users** (up to 100). Move to "In production" only if you want any Google account to be able to *reach* the allow-list check.
2. *APIs & Services > Credentials > Create credentials > OAuth client ID*: type **Web application**. Under **Authorised redirect URIs** paste the URI above, exactly. No JavaScript origins are needed.
3. Copy the **client ID** and **client secret**.

**Pass 2: give the app the settings**

```bash
# terraform.tfvars (not secret): the client ID and who is the first district officer
google_client_id = "1234-abc.apps.googleusercontent.com"
admin_emails     = "you@gmail.com"
terraform apply

deploy/scripts/put-secrets.sh --google-client-secret      # hidden prompt; never in Terraform state
aws ssm put-parameter --overwrite --type SecureString --name /aushadhi/prod/app/DEMO_MODE --value false   # optional: Google only
deploy/scripts/deploy-remote.sh --instance <id> --reconcile
```

Then open the site, choose **Continue with Google**, and sign in with the `admin_emails` account. It becomes a district officer; use **Access** in the sidebar to add everyone else with their role and facility.

What changes in each mode:

| `DEMO_MODE` | Google configured | Sign-in offered |
|---|---|---|
| true | no | one-click synthetic personas (the public demo) |
| true | yes | personas **and** Google (Google users still need a grant) |
| false | yes | **Google only.** The shared password is switched off, so every approval names a real person |
| false | no | shared password (the older private-pilot mode) |

The app refuses to start in production if Google is half configured, if `PUBLIC_BASE_URL` is not `https://`, or if Google is on with `DEMO_MODE=false` and no `admin_emails`.

Things worth knowing:

- **sslip.io**: Google accepts `https://<ip-with-dashes>.sslip.io/...` redirect URIs in testing, but this has not been exercised from the build environment. If Google refuses it, buy or borrow a domain, set `domain = "relay.example.org"` and point an A record at `terraform output public_ip`; the redirect URI follows automatically.
- **Switching someone off** (Access > Switch off) ends their session on their next request. The district officer cannot switch off the last active district officer.
- **Accounts are matched by verified email.** If someone's Google email changes, they lose access until re-added.
- Failed sign-ins and every access change are in the application log (`aushadhi.auth`) with grant ids, not email addresses.
- Rotating the OAuth client secret: create a new secret in Google, `put-secrets.sh --google-client-secret`, `--reconcile`, then delete the old one.

### Secret rotation

- `SECRET_KEY`: `put-secrets.sh --rotate-secret-key`, then `--reconcile`. Everyone is signed out.
- Demo password / OpenRouter key / Google client secret: run `put-secrets.sh` with the flag again, then `--reconcile`.
- Database password: PostgreSQL stores it, so changing the parameter alone breaks the app. Change it inside the database first, then in SSM, then reconcile.

### Kill switches (fastest first)

1. `AGENTS_ENABLED=false` in SSM, then `--reconcile`: the site keeps working on rules alone, no model calls at all.
2. `sudo docker compose ... stop app` on the instance (Session Manager): the site answers with an error, data is untouched.
3. Detach the Elastic IP, or set `web_ingress_cidrs = []` and apply: the site is unreachable from the internet (certificate renewal will need it reopened afterwards).

### Patching

Amazon Linux security updates install automatically; a weekly timer reboots only when an update needs it, never during a deploy, and the stack restarts by itself. Container-level fixes arrive by rebuilding the image (every push to `main`; Dependabot proposes dependency bumps weekly; a weekly scan re-checks the newest image and fails visibly if a new fixable HIGH or CRITICAL CVE appears).

## What the alarms mean

| Alarm | First thing to look at |
|---|---|
| App down | `/healthz` and `/readyz` from outside; `docker compose ps` on the instance |
| Backup stale / failed | `journalctl -u aushadhi-backup`; bucket permissions; disk space |
| CPU, CPU credits, memory, disk | the instance is the whole system: look for a runaway request or a full volume |
| 5xx rate | application logs in CloudWatch (`terraform output log_group`) |
| Instance / system status | AWS side; system failure auto-recovers the instance |
| Budget, GuardDuty, unusual API calls, root-account use | treat as a possible compromise until explained; rotate secrets, review CloudTrail |

## Accepted risks (single small instance, synthetic data)

- **One instance, one zone, one region.** A zone outage means downtime until you restore elsewhere. Acceptable for a demo; not for real clinics.
- **The rate limiter is per process.** Correct for one instance; scaling out needs a shared limiter or an edge limiter.
- **Image pulled from a public registry** (GHCR). Integrity comes from deploying by digest and verifying the signature, not from keeping the image secret.
- **sslip.io is a free third-party DNS service.** If it is down, use the IP address or set a real `domain`.
- **No WAF and no load balancer.** Caddy, the app limits and the security group are the front line.

## Scale-up path (when this is no longer a demo)

Managed PostgreSQL (RDS, multi-AZ) first, then an ALB plus two app instances (or ECS Fargate) with the rate limiter moved to the edge, WAF in front, a second region for disaster recovery, and a real identity provider instead of the shared password. The container image and the decisions in D-024 and D-043 to D-046 already assume this order.

## Verifying changes without AWS

`deploy/scripts/smoke.sh` rehearses the real deploy on any machine with Docker: it builds the image, pushes it to a throwaway local registry, deploys by digest with the real scripts, proves a bad release rolls back, takes a backup, restores it and checks the data survives a restart. CI runs it on every push, along with Terraform validation, mocked-provider plan tests and a security scan.
