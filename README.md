# docklogs

Minimal, zero-dependency web dashboard for viewing Docker container logs, request response times, service files, and triggering one-click `git pull` + `docker compose up -d --build` deploys.

## Features

- **Live logs** from Docker containers via `/var/run/docker.sock` (auto-refresh every 3s, pauses DOM updates while selecting text)
- **Request speed** (`ms` / `s`) parsed from Caddy JSON access logs with average latency
- **Status dots** for each configured container
- **File browser** with filename filter and one-click copy
- **One-click `pull & deploy`** per service (`git fetch && git reset --hard origin/main && docker compose up -d --build <container>`)
- **One-click copy** for filtered logs and viewed files

## Configuration

Set via environment variables:

| Variable | Description | Default |
|---|---|---|
| `SERVICES_JSON` | JSON list of `{"id", "container", "dir", "path_prefix"}` | single `app` service |
| `SERVICES_FILE` | Path to a JSON file containing the same list | `""` |
| `WORKSPACE` | Host/container path containing `docker-compose.yml` & repos | `/workspace` |
| `COMPOSE_PROJECT_NAME` | Compose project name | basename of `WORKSPACE` |
| `CADDY_CONTAINER` | Caddy container name for request timing (optional) | `""` |
| `GH_TOKEN` / `GH_TOKEN_FILE` | GitHub token for private repos during `git pull` / build | `""` |
| `TITLE` | Page title | `logs` |
| `PORT` | HTTP listen port | `8000` |

## Example `docker-compose.yml`

```yaml
services:
  docklogs:
    build: .
    container_name: docklogs
    restart: unless-stopped
    environment:
      WORKSPACE: /opt/my-stack
      COMPOSE_PROJECT_NAME: my-stack
      CADDY_CONTAINER: caddy
      TITLE: my-stack logs
      SERVICES_JSON: '[{"id":"api","container":"my-api","dir":"api","path_prefix":"/api"}]'
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - /opt/my-stack:/opt/my-stack
    ports:
      - "8000:8000"
```
