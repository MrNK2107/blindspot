# Deployment guide

Blindspot ships with a single CI workflow (`.github/workflows/ci.yml`) that runs
tests, deploys the report to GitHub Pages, and pushes the Docker image to GHCR and
Docker Hub — all free, all automated on every push to `main`.

---

## 1. GitHub Pages

**What you get:** `https://mrnk2107.github.io/blindspot/`

| Path | Contents |
|---|---|
| `/` | Landing page with links to both reports |
| `/report/report.html` | Fresh quick-run report (re-generated on every push) |
| `/release/report.html` | Full 480-task report from `results/release/report.html` |

### One-time setup (do this once in the GitHub web UI)

1. Go to **Settings → Pages** in the repo.
2. Under **Build and deployment → Source**, select **GitHub Actions**.
3. Save. Done — the workflow handles the rest.

The `pages` job in the workflow runs only on pushes to `main`/`master`.
It regenerates the quick report, copies the committed release report, and deploys
both alongside a landing `index.html`.

---

## 2. GHCR (GitHub Container Registry)

**What you get:** `ghcr.io/mrnk2107/blindspot:latest`

```bash
docker pull ghcr.io/mrnk2107/blindspot:latest
docker run --rm -v "$PWD/out:/app/out" ghcr.io/mrnk2107/blindspot:latest
# → writes out/report.html
```

### Setup

**No setup needed.** The workflow uses the automatic `GITHUB_TOKEN` to push to GHCR.
The image is built for `linux/amd64` and `linux/arm64` (Apple Silicon compatible).

After the first push, the package appears at:
`https://github.com/MrNK2107/blindspot/pkgs/container/blindspot`

To make the package **public** (so anyone can pull without logging in):
1. Go to **Packages** in your GitHub profile.
2. Click `blindspot` → **Package settings**.
3. Under **Danger Zone**, change visibility to **Public**.

---

## 3. Docker Hub

**What you get:** `mrnk2107/blindspot:latest`

```bash
docker pull mrnk2107/blindspot:latest
docker run --rm -v "$PWD/out:/app/out" mrnk2107/blindspot:latest
```

### One-time setup

1. Create a [Docker Hub](https://hub.docker.com) account with username `mrnk2107`
   (or your preferred username — update `DOCKERHUB_USERNAME` below to match).
2. Generate an access token:
   **Account Settings → Security → New Access Token** → name it `blindspot-ci`, read/write.
3. Add two **repository secrets** in GitHub:
   **Settings → Secrets and variables → Actions → New repository secret**

   | Name | Value |
   |---|---|
   | `DOCKERHUB_USERNAME` | `mrnk2107` |
   | `DOCKERHUB_TOKEN` | *(your access token)* |

If the secrets are absent the Docker Hub push is skipped gracefully; GHCR still works.

---

## Tags produced on every push to `main`

| Tag | Meaning |
|---|---|
| `latest` | Always points to the most recent `main` build |
| `main` | Branch name |
| `sha-<short>` | Exact commit SHA (e.g. `sha-ebea423`) |
| `1.0.0` / `1.0` | Set automatically when you `git tag v1.0.0` and push |

---

## Running the image

```bash
# Quick run — no API key, no GPU needed (~18 s)
docker run --rm -v "$PWD/out:/app/out" ghcr.io/mrnk2107/blindspot:latest
# → out/report.html

# Run the full test suite inside the container
docker run --rm ghcr.io/mrnk2107/blindspot:latest pytest -q

# Mutation testing inside the container (~80 s)
docker run --rm ghcr.io/mrnk2107/blindspot:latest python scripts/mutate.py

# Evaluate a real model (needs Ollama running on the host)
docker run --rm \
  -e OLLAMA_HOST=http://host.docker.internal:11434 \
  -v "$PWD/out:/app/out" \
  ghcr.io/mrnk2107/blindspot:latest \
  blindspot all --quick --model ollama:gemma3:4b --out /app/out
```

---

## Summary

| Deployment | URL | Setup needed |
|---|---|---|
| GitHub Pages | `mrnk2107.github.io/blindspot/` | Enable Pages in repo Settings (once) |
| GHCR | `ghcr.io/mrnk2107/blindspot:latest` | None — uses `GITHUB_TOKEN` |
| Docker Hub | `mrnk2107/blindspot:latest` | Add `DOCKERHUB_USERNAME` + `DOCKERHUB_TOKEN` secrets |
