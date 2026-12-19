# haystack-lite
Distributed Photo Storage System using Docker, Flask, MongoDB, Redis and NGINX.
# Haystack-lite (Lab 3)

## Layout
- `machine-a/` : NGINX (reverse proxy) + Flask app + MongoDB (directory) + Redis (metadata cache)
- `machine-b/` : Flask storage service + Redis (photo cache) + photo files on a Docker volume

## Run (two machines)
1. Machine B:  `cd machine-b && docker compose up -d --build`
2. Machine A:  edit `machine-a/.env` -> `STORAGE_HOST=<Machine B IP>`, then `cd machine-a && docker compose up -d --build`
3. Open `http://<Machine A IP>/` in a browser.

## Run (one machine, for development)
Machine B listens on host port 5001, so set `STORAGE_HOST=host.docker.internal`
(Docker Desktop) or your PC's LAN IP in `machine-a/.env`, start B first, then A.

## Quick test
    curl -F file=@cat.jpg http://<A>/upload
    curl -i http://<A>/photos/<id>         # X-Cache: MISS then HIT
    curl -i http://<A>/store/<id> -o /dev/null   # X-Cache: MISS then HIT
