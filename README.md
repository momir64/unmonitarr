# unmonitarr

Unmonitors movies in Radarr and episodes in Sonarr once they are watched in Jellyfin, so they don't get downloaded again.

## What it does

- Reads watched movies and episodes from the last `recent_days` days, including ones marked as watched by hand.
- Unmonitors them in Radarr and Sonarr, and optionally tags the movie or show and deletes the file.
- With `remonitor` on, monitors them again after you mark them as unwatched. It only does this for items it unmonitored itself, which it records in `state.json`.

Items have to still be in the Jellyfin library. Movies are matched by IMDb ID, shows by TVDB ID. Whole seasons and shows are not unmonitored.

## Requirements

- Linux with systemd
- Python 3 with `requests` and `yaml`
- Jellyfin, Radarr and Sonarr

```bash
sudo apt install python3-requests python3-yaml
```

## Install

```bash
sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin unmonitarr
sudo mkdir -p /opt/unmonitarr
sudo cp unmonitarr.py /opt/unmonitarr/
sudo cp config.example.yml /opt/unmonitarr/config.yml
sudo nano /opt/unmonitarr/config.yml
sudo chown -R unmonitarr:unmonitarr /opt/unmonitarr
sudo chmod 600 /opt/unmonitarr/config.yml
sudo cp unmonitarr.service unmonitarr.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now unmonitarr.timer
```

It runs as its own user and can only write to `/opt/unmonitarr`.

API keys:

- Jellyfin: Dashboard -> API Keys
- Radarr and Sonarr: Settings -> General

## Config

| Key | Default | Meaning |
|---|---|---|
| `jellyfin.address` | required | `host:port` of Jellyfin |
| `jellyfin.apikey` | required | API key |
| `jellyfin.user` | all users | only count what this user watched |
| `jellyfin.remonitor` | `false` | monitor again after marking as unwatched |
| `jellyfin.recent_days` | `30` | how far back to look for watched items |
| `radarr.enabled`, `sonarr.enabled` | `false` | process this service |
| `radarr.address`, `sonarr.address` | required if enabled | `host:port` |
| `radarr.apikey`, `sonarr.apikey` | required if enabled | API key |
| `radarr.tag`, `sonarr.tag` | none | tag added to watched movies or shows |
| `radarr.unmonitor`, `sonarr.unmonitor` | `true` | unmonitor watched items |
| `radarr.delete_file`, `sonarr.delete_file` | `false` | delete the files of watched items |

## Usage

Run once and see the output:

```bash
sudo systemctl start unmonitarr && sudo journalctl -u unmonitarr -n 40 --no-pager
```

Check when it runs next:

```bash
systemctl list-timers unmonitarr.timer
```

To change the interval, edit `OnUnitActiveSec` in `/etc/systemd/system/unmonitarr.timer`, then run `sudo systemctl daemon-reload && sudo systemctl restart unmonitarr.timer`.
