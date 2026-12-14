# Repo du Homelab
Conf de mon nas maison

## Decisions d'architecture
1. Portainer pour la surcouche UI aux docker composes qu'on run
2. Plex > jellyfin ( dû a ma tele Hisense exotique) : netflix du pirate
3. Immmich : index photo et galerie photos maison: ça a l'air bien
4. adguard : pour bloquer les publicités et les trackers, mais surtout pour jouer avec le réseau à la maison
5. DHCP on adguard du à la box Bouygues : 
6. Ip fixe du nas 192.168.1.12
7. tailscale 
8. Caddy + réécriture AdGuard `*.maison.lan` : `http://plex.maison.lan:8888` au lieu de `192.168.1.12:32400` (liste dans `stacks/caddy/Caddyfile`, page d'accueil sur `http://maison.lan:8888`). Port 8888 car le 80 est pris par le nginx d'UGOS

## Comment on déploie:
1. push sur main
2. tag commit en release
3. scp via tailscale sur le nas
4. docker compose up -d

## Les secrets

| Secret | utilisé par        | Description |
|---|--------------------|---|
| `TS_OAUTH_CLIENT_ID` | tout les workflows | Tailscale OAuth client ID for `tag:ci` |
| `TS_OAUTH_SECRET` | tout les workflows | Tailscale OAuth client secret |
| `NAS_SSH_PRIVATE_KEY` | tout les workflows      | SSH private key to scp files to the NAS |
| `PORTAINER_TOKEN` | tout les workflows      | Portainer access token for `ci-bot` user |
| `ADGUARD_ADMIN_PASSWORD_HASH` | adguard            | bcrypt hash of AdGuard admin password |
| `PROTON_WIREGUARD_PRIVATE_KEY` | downloads | WireGuard private key of a ProtonVPN config (P2P + NAT-PMP) |

## Required GitHub Variables (non-secret)

| Variable | Value | Description |
|---|---|---|
| `NAS_TAILSCALE_HOSTNAME` | `nas-maison` | Tailscale hostname of the NAS |
| `NAS_SSH_USER` | `mishanh` | SSH user on the NAS |
| `PORTAINER_URL` | `http://nas-maison:9000` | Portainer base URL via Tailscale |
| `PORTAINER_ENDPOINT_ID` | `3` | Portainer endpoint (environment) ID |

## Si on casse un truck

???

### La CI n'arrive plus en SSH sur le NAS (timeout sur le port 22)
UGOS reconstruit la chaîne `UG_SSH_INPUT` (au boot / quand on touche aux réglages SSH)
en n'autorisant que le LAN, donc Tailscale (`100.64.0.0/10`) est bloqué.
Un timer systemd (`tailscale-ssh-allow.timer`) remet la règle chaque minute.
Installé par `ansible/nas-firewall.yml`, à lancer depuis le LAN :

    ansible-playbook -i ansible/inventory.ini ansible/nas-firewall.yml -e ansible_host=192.168.1.12

Vérifier : `sudo iptables -S UG_SSH_INPUT` et `journalctl -u tailscale-ssh-allow`.


##