#!/usr/bin/env python3

from datetime import datetime, timedelta, timezone
from typing import Callable
import requests
import json
import yaml
import sys
import os


class WatchedMonitor(object):
    def __init__(self):
        self.recent_days = 30

        self.jellyfin_address = ""
        self.jellyfin_apikey = ""
        self.jellyfin_user = None
        self.jellyfin_remonitor = False

        self.radarr_use = False
        self.radarr_address = ""
        self.radarr_apikey = ""
        self.radarr_tag = None
        self.radarr_unmonitor = True
        self.radarr_delete_file = False

        self.sonarr_use = False
        self.sonarr_address = ""
        self.sonarr_apikey = ""
        self.sonarr_tag = None
        self.sonarr_unmonitor = True
        self.sonarr_delete_file = False

        self.unmonitored = {"movies": [], "episodes": []}

    def config_import(self, config_file):
        with open(os.path.join(sys.path[0], config_file), "r") as ymlfile:
            cfg = yaml.safe_load(ymlfile)

        jellyfin = cfg["jellyfin"]
        self.jellyfin_address = jellyfin["address"]
        self.jellyfin_apikey = jellyfin["apikey"]
        self.jellyfin_user = jellyfin.get("user")
        self.jellyfin_remonitor = jellyfin.get("remonitor", False)
        self.recent_days = jellyfin.get("recent_days", 30)

        self.radarr_use, self.radarr_address, self.radarr_apikey, self.radarr_tag, self.radarr_unmonitor, self.radarr_delete_file = arr_config(cfg.get("radarr"))
        self.sonarr_use, self.sonarr_address, self.sonarr_apikey, self.sonarr_tag, self.sonarr_unmonitor, self.sonarr_delete_file = arr_config(cfg.get("sonarr"))

    def state_load(self):
        try:
            with open(os.path.join(sys.path[0], "state.json"), "r") as state_file:
                self.unmonitored = json.load(state_file)
        except FileNotFoundError:
            pass

    def state_save(self):
        path = os.path.join(sys.path[0], "state.json")
        with open(path + ".tmp", "w") as state_file:
            json.dump(self.unmonitored, state_file)
        os.replace(path + ".tmp", path)

    def remember(self, kind, key):
        if key not in self.unmonitored[kind]:
            self.unmonitored[kind].append(key)
            self.state_save()

    def forget(self, kind, key):
        if key in self.unmonitored[kind]:
            self.unmonitored[kind].remove(key)
            self.state_save()

    @staticmethod
    def request(service, method, url, **kwargs):
        response = requests.request(method, url, timeout=60, **kwargs)

        if response.status_code == 401:
            sys.exit("ERROR: Unauthorized request to " + service + " API. Are you sure the API key is correct?")

        response.raise_for_status()
        return response.json() if response.content else None

    def jellyfin_get(self, path, params=None):
        headers = {"Authorization": "MediaBrowser Token=\"" + self.jellyfin_apikey + "\""}
        return self.request("Jellyfin", "GET", "http://" + self.jellyfin_address + path, params=params, headers=headers)

    def radarr_request(self, method, path, **kwargs):
        headers = {"X-Api-Key": self.radarr_apikey}
        return self.request("Radarr", method, "http://" + self.radarr_address + "/api/v3/" + path, headers=headers, **kwargs)

    def sonarr_request(self, method, path, **kwargs):
        headers = {"X-Api-Key": self.sonarr_apikey}
        return self.request("Sonarr", method, "http://" + self.sonarr_address + "/api/v3/" + path, headers=headers, **kwargs)

    def jellyfin_get_users(self):
        users = [user for user in self.jellyfin_get("/Users") if not self.jellyfin_user or user["Name"].lower() == self.jellyfin_user.lower()]

        if not users:
            sys.exit("ERROR: Jellyfin user not found: " + str(self.jellyfin_user))

        return users

    def jellyfin_get_items(self, item_type, **params):
        params.update({"recursive": "true", "includeItemTypes": item_type, "fields": "ProviderIds"})
        return self.jellyfin_get("/Items", params)["Items"]

    def jellyfin_get_states(self, item_type, get_keys: Callable[[dict], list]):
        recent_date = datetime.now(timezone.utc) - timedelta(days=self.recent_days)
        present = set()
        watched = set()
        recent = set()

        for user in self.jellyfin_get_users():
            for item in self.jellyfin_get_items(item_type, userId=user["Id"]):
                keys = get_keys(item)
                present.update(keys)

                user_data = item.get("UserData", {})
                if not user_data.get("Played"):
                    continue

                watched.update(keys)

                last_played = user_data.get("LastPlayedDate")
                if not last_played or datetime.strptime(last_played[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc) >= recent_date:
                    recent.update(keys)

        return recent, present - watched

    def jellyfin_get_movie_states(self):
        def get_keys(movie):
            imdbid = movie.get("ProviderIds", {}).get("Imdb")
            return [imdbid] if imdbid else []

        return self.jellyfin_get_states("Movie", get_keys)

    def jellyfin_get_episode_states(self):
        series_tvdbids = {show["Id"]: show.get("ProviderIds", {}).get("Tvdb") for show in self.jellyfin_get_items("Series")}

        def get_keys(episode):
            show_tvdb = series_tvdbids.get(episode.get("SeriesId"))
            season_no = episode.get("ParentIndexNumber")
            first_ep = episode.get("IndexNumber")

            if not show_tvdb or season_no is None or first_ep is None:
                return []

            last_ep = episode.get("IndexNumberEnd") or first_ep
            return [episode_key(show_tvdb, season_no, ep_no) for ep_no in range(first_ep, last_ep + 1)]

        return self.jellyfin_get_states("Episode", get_keys)

    def radarr(self):
        watched, unwatched = self.jellyfin_get_movie_states()
        remonitor = unwatched.intersection(self.unmonitored["movies"]) if self.jellyfin_remonitor else set()
        tag_id = tag_get_id(self.radarr_request, self.radarr_tag) if self.radarr_tag else None

        for movie in self.radarr_request("GET", "movie"):
            imdbid = movie.get("imdbId")

            if imdbid in watched:
                unmonitor = self.radarr_unmonitor and movie["monitored"]
                add_tag = tag_id is not None and tag_id not in movie["tags"]

                if unmonitor:
                    movie["monitored"] = False
                if add_tag:
                    movie["tags"].append(tag_id)

                if unmonitor or add_tag:
                    self.radarr_request("PUT", "movie/" + str(movie["id"]), json=movie)
                    print("Radarr: " + ("unmonitored " if unmonitor else "tagged ") + movie["title"])
                if unmonitor:
                    self.remember("movies", imdbid)

                if self.radarr_delete_file and "movieFile" in movie:
                    self.radarr_request("DELETE", "moviefile/" + str(movie["movieFile"]["id"]))
                    print("Radarr: deleted file of " + movie["title"])

            elif imdbid in remonitor:
                movie["monitored"] = True
                if tag_id in movie["tags"]:
                    movie["tags"].remove(tag_id)

                self.radarr_request("PUT", "movie/" + str(movie["id"]), json=movie)
                print("Radarr: monitored again " + movie["title"])
                self.forget("movies", imdbid)

    def sonarr_set_monitored(self, show, episodes, monitored):
        if not episodes:
            return

        self.sonarr_request("PUT", "episode/monitor", json={"episodeIds": [episode["id"] for episode in episodes], "monitored": monitored})

        for episode in episodes:
            key = episode_key(show["tvdbId"], episode["seasonNumber"], episode["episodeNumber"])
            action = "monitored again " if monitored else "unmonitored "
            print("Sonarr: " + action + show["title"] + " - S" + str(episode["seasonNumber"]).zfill(2) + "E" + str(episode["episodeNumber"]).zfill(2))

            if monitored:
                self.forget("episodes", key)
            else:
                self.remember("episodes", key)

    def sonarr(self):
        watched, unwatched = self.jellyfin_get_episode_states()
        remonitor = unwatched.intersection(self.unmonitored["episodes"]) if self.jellyfin_remonitor else set()
        show_tvdbids = {key.split(":")[0] for key in watched | remonitor}
        tag_id = tag_get_id(self.sonarr_request, self.sonarr_tag) if self.sonarr_tag else None

        for show in self.sonarr_request("GET", "series"):
            if str(show.get("tvdbId")) not in show_tvdbids:
                continue

            episodes = self.sonarr_request("GET", "episode", params={"seriesId": show["id"], "includeEpisodeFile": "true"})
            keys = {episode["id"]: episode_key(show["tvdbId"], episode["seasonNumber"], episode["episodeNumber"]) for episode in episodes}
            watched_episodes = [episode for episode in episodes if keys[episode["id"]] in watched]

            if watched_episodes and tag_id is not None and tag_id not in show["tags"]:
                show["tags"].append(tag_id)
                self.sonarr_request("PUT", "series/" + str(show["id"]), json=show)
                print("Sonarr: tagged " + show["title"])

            if self.sonarr_unmonitor:
                self.sonarr_set_monitored(show, [episode for episode in watched_episodes if episode["monitored"]], False)

            self.sonarr_set_monitored(show, [episode for episode in episodes if keys[episode["id"]] in remonitor], True)

            if self.sonarr_delete_file:
                for file_id in sorted({episode["episodeFile"]["id"] for episode in watched_episodes if "episodeFile" in episode}):
                    self.sonarr_request("DELETE", "episodefile/" + str(file_id))
                    print("Sonarr: deleted an episode file of " + show["title"])


def arr_config(section):
    section = section or {}
    use = section.get("enabled", False)
    address = section["address"] if use else ""
    apikey = section["apikey"] if use else ""
    return use, address, apikey, section.get("tag"), section.get("unmonitor", True), section.get("delete_file", False)


def tag_get_id(arr_request, label):
    for tag in arr_request("GET", "tag"):
        if tag["label"] == label:
            return tag["id"]

    return arr_request("POST", "tag", json={"label": label})["id"]


def episode_key(show_tvdb, season_no, ep_no):
    return str(show_tvdb) + ":" + str(season_no) + ":" + str(ep_no)


if __name__ == "__main__":
    app = WatchedMonitor()
    app.config_import("config.yml")
    app.state_load()

    if app.radarr_use:
        app.radarr()

    if app.sonarr_use:
        app.sonarr()
