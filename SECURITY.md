# Security policy

Aushadhi Relay is a **decision-support prototype built on synthetic data**. It is not approved for real patient or facility data, and the policy rules in it are labelled synthetic.

## Reporting a vulnerability

Please report privately through GitHub: the repository's **Security** tab, then **Report a vulnerability**. Include what you found, how to reproduce it, and the impact you think it has. Please do not open a public issue for it. This is a solo project: expect an acknowledgement within a few days, not hours.

In scope: the application and API, the container image, the deployment scripts and Terraform, and the CI/CD workflows. Of particular interest: any path by which a model's output, or text inside a note, can approve, dispatch or close a case, or change a quantity (the design says there is none, D-003 and D-006).

## What the design promises

- **Humans approve; agents never do.** The agent can only choose among options that deterministic code has already verified; approval needs a signed-in human with the right role.
- **Sign-in is Google OpenID Connect (code flow, PKCE, state and nonce), and being a Google user grants nothing:** access needs a row in an admin-managed allow-list, checked on every request, so switching someone off takes effect at once. Only a district officer manages the list, and the last active one cannot be removed (D-051).
- **No secrets in the repository, image or CI.** Secrets live in encrypted SSM parameters and reach the app through a memory-only file; `gitleaks` runs on every push.
- **Production refuses unsafe settings** at start-up (weak keys, demo mode with a live model, and so on).
- **Supply chain:** pinned base image and action versions (by digest or commit), dependency audit, image scan, signed images, deploy by digest only, and a human approval before every production deploy.

The detailed list of controls is in [docs/08-deployment.md](docs/08-deployment.md) and decisions D-044 to D-046.

## Supported versions

Only the latest commit on `main` is supported.
