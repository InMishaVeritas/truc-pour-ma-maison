# Downloads stack (ProtonVPN + qBittorrent + Prowlarr + Radarr)

Type a movie name in Radarr → it finds a torrent via Prowlarr → qBittorrent downloads
it through ProtonVPN → Radarr hardlinks it into `/volume2/mouvies` → Plex picks it up.

| Service     | URL                        | Behind VPN |
|-------------|----------------------------|------------|
| Radarr      | http://192.168.1.12:7878   | no (metadata only) |
| Prowlarr    | http://192.168.1.12:9696   | yes |
| qBittorrent | http://192.168.1.12:8080   | yes, with kill-switch |

Requires a **paid Proton plan** (Plus/Unlimited): free plans block P2P and port forwarding.

## Folders
- `/volume2/downloads/movies` — qBittorrent download dir (create it, owned by 1000:10)
- `/volume2/mouvies` — Plex library, Radarr root folder
- `/volume2/docker/{gluetun,qbittorrent,prowlarr,radarr}` — configs

## Deploy
Automatic: any push to `main` touching `stacks/downloads/**` runs
`.github/workflows/deploy-downloads.yml` (or run it by hand from the Actions tab).
It joins Tailscale, builds the `.env` from GitHub secrets, runs
`ansible/deploy-stack.yml` (copies files to `/volume2/docker/stacks/downloads`,
`docker compose up --wait`) and fails if the VPN IP equals the home IP.

Secrets / variables it needs (on top of the shared Tailscale + SSH ones):

| Name | Kind | Value |
|---|---|---|
| `PROTON_WIREGUARD_PRIVATE_KEY` | secret | `PrivateKey` from a Proton WireGuard config with NAT-PMP on |
| `PROTON_SERVER_COUNTRIES` | variable (optional) | default `Switzerland,Netherlands` |

`.env.example` documents the generated file, for running by hand.

## Check the VPN is actually used
```bash
docker exec gluetun wget -qO- https://ipinfo.io        # must NOT be your Bouygues IP
docker exec qbittorrent curl -s https://ipinfo.io      # same Proton IP
docker logs gluetun | grep -i "port forwarded"          # forwarded port
```

## App settings as code
`arr-config.yml` holds the settings of qBittorrent, Radarr and Prowlarr (save paths,
VPN interface binding, root folder, download client, Plex link, indexers,
FlareSolverr, Prowlarr→Radarr sync). Every deploy applies it:
- qBittorrent: keys edited in `qBittorrent.conf` (container stopped/started only if something differs);
- Radarr/Prowlarr: `ansible/files/arr_sync.py` reconciles through their APIs.

Only listed settings are managed; things done in the UIs are kept. Nothing is deleted.
API keys and the Plex token are read on the NAS at deploy time (no GitHub secret).
**Add an indexer** = add it under `prowlarr.indexers` and push.

Dry run from the LAN (shows what would change, applies nothing):
```bash
ansible-playbook -i ansible/inventory.ini ansible/deploy-stack.yml --check \
  -e ansible_host=192.168.1.12 -e stack=downloads -e env_file=/dev/null
```

## Still manual (once)
- qBittorrent: your own Web UI password.
- Radarr/Prowlarr: the login created at first launch.
- Radarr: Plex sign-in (*Authenticate with Plex.tv*) — after that the token is managed.

## First-time setup (once)
1. **qBittorrent** (`:8080`): temp password is in `docker logs qbittorrent`.
   - Options → Web UI: set a real password, tick *Bypass authentication for clients on localhost*
     (lets gluetun push the forwarded port).
   - Options → Downloads: default save path `/volume2/downloads`.
   - Options → Advanced → Network interface: `tun0` (second kill-switch layer).
2. **Prowlarr** (`:9696`): add indexers (e.g. YTS, 1337x, Torrent9…).
   - Cloudflare-protected sites (1337x…): Settings → Indexers → **+** → FlareSolverr,
     tag `flaresolverr`, host `http://localhost:8191/`. Then give the indexer the same tag.
   Settings → Apps → add Radarr: Prowlarr server `http://localhost:9696`,
   Radarr server `http://172.30.0.10:7878`, API key from Radarr → Settings → General.
3. **Radarr** (`:7878`):
   - Settings → Media Management → Root folder `/volume2/mouvies`; *Use hardlinks instead of copy*: on.
   - Settings → Download Clients → qBittorrent: host `172.30.0.2`, port `8080`, category `radarr`.
   - Settings → Connect → Plex Media Server: host `192.168.1.12`, port `32400` (auth with Plex)
     so the library refreshes when a movie lands.
   - Settings → Profiles: pick a quality profile (1080p is a good default for the N100).
4. Use it: Movies → **Add New** → type the title → *Add + Search*.
