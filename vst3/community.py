"""Read-only, revision-pinned community catalog with an offline fallback."""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml

from engine import web_server as web
from .program import ROOT, atomic_bytes, engine_params, patch_layers, sample_path

REPOSITORY = "bassimatte/mantice"
API = f"https://api.github.com/repos/{REPOSITORY}"
RAW = f"https://raw.githubusercontent.com/{REPOSITORY}"
MANIFEST = "shared/manifest.json"
SAVE_LIMIT = 12 * 1024 * 1024
ASSET_LIMIT = 16 * 1024 * 1024
CATALOG_SCHEMA = 1
PRESET_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
GIT_SHA = re.compile(r"[a-f0-9]{40}")
SHARED_TABLE = re.compile(r"shared/wavetables/([a-f0-9]{64})\.wav")
FALLBACK_SAMPLE = "singing_bowl.ogg"


def get(url, limit, etag=None):
    """Fetch only public data, with no account credentials."""
    headers = {"User-Agent": "MANTICE-VST3"}
    if etag:
        headers["If-None-Match"] = etag
    try:
        with urlopen(Request(url, headers=headers), timeout=12) as result:
            contents = result.read(limit + 1)
            if len(contents) > limit:
                raise ValueError("A community catalog file exceeds its size limit.")
            return contents, result.headers.get("ETag")
    except HTTPError as exc:
        if exc.code == 304 and etag:
            return None, etag
        raise


def git_blob(data):
    # This is Git's blob identifier, used to reuse matching bundled or cached files.
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


def read_matching(path, sha, limit):
    if not path.is_file() or path.stat().st_size > limit:
        return None
    data = path.read_bytes()
    return data if git_blob(data) == sha else None


class CommunityCatalog:
    def __init__(self, library=None):
        self.cache = (Path(os.environ["MANTICE_VST3_DATA"]) if library is None else Path(library)) / "community"
        self.catalog_file = self.cache / "catalog.json"
        self._bundled = None

    def snapshot(self):
        try:
            if self.catalog_file.stat().st_size <= SAVE_LIMIT:
                state = json.loads(self.catalog_file.read_bytes())
                if (state["schema"] == CATALOG_SCHEMA and isinstance(state["presets"], dict)
                        and isinstance(state["synced_at"], str)):
                    return state
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if self._bundled is None:
            manifest = (ROOT / MANIFEST).read_bytes()

            def load_preset(preset_id):
                path = ROOT / f"shared/{preset_id}.yaml"
                return path.read_bytes() if path.is_file() else None

            self._bundled = {
                "presets": self._load_catalog(manifest, load_preset, self._resolve_bundled_audio),
                "synced_at": None,
            }
        return self._bundled

    def _resolve_bundled_audio(self, source, key):
        table = SHARED_TABLE.fullmatch(source)
        if table and key == "wavetable_source":
            source = f"wavetables/shared/{table[1]}.wav"
        path = sample_path(source)
        if key == "source" and not path.is_file():
            return FALLBACK_SAMPLE
        if key == "wavetable_source" and not path.is_file():
            raise ValueError(f"Wavetable unavailable: {path.name}")
        return source

    def _load_catalog(self, manifesto, load_preset, resolve):
        manifest = json.loads(manifesto)
        if not isinstance(manifest, dict):
            raise ValueError("The community manifest has an invalid format.")
        catalog = {}
        for preset_id, value in manifest.items():
            if not PRESET_ID.fullmatch(preset_id):
                continue
            raw = load_preset(preset_id)
            if raw is None:
                continue  # Older manifests sometimes retain removed IDs.
            preset = yaml.safe_load(raw)
            if not isinstance(preset, dict):
                raise ValueError(f"Invalid community preset: {preset_id}")
            params = web._preset_to_ui_params(preset)
            missing = 0
            for layer, key in patch_layers({"params": params}):
                source = layer.get(key)
                if source:
                    layer[key] = resolve(source, key)
                    missing += key == "source" and layer[key] == FALLBACK_SAMPLE and source != FALLBACK_SAMPLE
            engine_params(params)
            info = value if isinstance(value, dict) else {"name": value}
            stamp = re.search(r"_(\d{4})(\d{2})(\d{2})_[a-f0-9]+$", preset_id)
            created = "-".join(stamp.groups()) + "T00:00:00Z" if stamp else None
            entry = {
                "id": preset_id,
                "name": str(info.get("name") or params.get("name") or preset_id),
                "author": str(info.get("author") or "Anonymous"),
                "created": info.get("created") or created,
                **web._gallery_preset_summary(params),
            }
            catalog[preset_id] = {"params": params, "entry": entry, "fallbacks": missing}
        return catalog

    def refresh(self):
        self.cache.mkdir(parents=True, exist_ok=True)
        with (self.cache / "refresh.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another MANTICE instance is refreshing the gallery.") from exc
            return self._refresh()

    def _refresh(self):
        previous = self.snapshot()
        assets_available = all(
            not layer.get(key) or sample_path(layer[key]).is_file()
            for item in previous["presets"].values()
            for layer, key in patch_layers({"params": item["params"]})
        )
        data, etag = get(f"{API}/commits/main", 1024 * 1024, previous.get("etag") if assets_available else None)
        updated_at = datetime.now(timezone.utc).isoformat()
        if data is None:
            return self._save({**previous, "synced_at": updated_at})
        commit = json.loads(data)
        revision = commit["sha"]
        tree = commit["commit"]["tree"]["sha"]
        if not GIT_SHA.fullmatch(revision) or not GIT_SHA.fullmatch(tree):
            raise ValueError("GitHub returned an invalid catalog revision.")
        if previous.get("tree") == tree and assets_available:
            return self._save({**previous, "etag": etag, "synced_at": updated_at})
        listing, _ = get(f"{API}/git/trees/{tree}?recursive=1", 4 * 1024 * 1024)
        listing = json.loads(listing)
        if listing.get("truncated"):
            raise ValueError("GitHub returned an incomplete catalog listing.")
        blobs = {entry["path"]: entry["sha"] for entry in listing["tree"] if entry["type"] == "blob"}
        blobs_dir = self.cache / "preset-data"

        def blob_sha(path):
            sha = blobs[path]
            if not GIT_SHA.fullmatch(sha):
                raise ValueError("GitHub returned an invalid file identifier.")
            return sha

        def download(path, limit, *local_candidates):
            sha = blob_sha(path)
            for local in local_candidates:
                data = read_matching(local, sha, limit)
                if data is not None:
                    return data
            data, _ = get(f"{RAW}/{revision}/{quote(path)}", limit)
            if git_blob(data) != sha:
                raise ValueError(f"Community file integrity check failed: {Path(path).name}")
            return data

        def load_preset(preset_id):
            path = f"shared/{preset_id}.yaml"
            if path not in blobs:
                return None
            sha = blob_sha(path)
            cached = blobs_dir / sha
            limit = 256 * 1024
            data = read_matching(cached, sha, limit)
            if data is None:
                data = download(path, limit, ROOT / path)
                atomic_bytes(cached, data)
            return data

        def resolve(source, key):
            table = SHARED_TABLE.fullmatch(source)
            if table:
                relative = f"wavetables/shared/{table[1]}.wav"
                repository_path = source
            else:
                original = sample_path(source)
                repository_path = f"samples/{source}"
                if repository_path not in blobs:
                    if key == "source":
                        return source if original.is_file() else FALLBACK_SAMPLE
                    raise ValueError(f"Wavetable unavailable: {original.name}")
                sha = blob_sha(repository_path)
                if (read_matching(ROOT / repository_path, sha, ASSET_LIMIT) is not None
                        and read_matching(original, sha, ASSET_LIMIT) is not None):
                    return source
                folder = "wavetables" if key == "wavetable_source" else "freesound_cache"
                relative = f"{folder}/community-{sha}{original.suffix}"
            destination = sample_path(relative)
            data = download(repository_path, ASSET_LIMIT, destination)
            if table and hashlib.sha256(data).hexdigest() != table[1]:
                raise ValueError("A community wavetable failed its content hash check.")
            if read_matching(destination, blobs[repository_path], ASSET_LIMIT) is None:
                atomic_bytes(destination, data)
            return relative

        presets = self._load_catalog(download(MANIFEST, 1024 * 1024, ROOT / MANIFEST), load_preset, resolve)
        return self._save({"tree": tree, "etag": etag, "presets": presets, "synced_at": updated_at})

    def _save(self, snapshot):
        state = {**snapshot, "schema": CATALOG_SCHEMA}
        data = json.dumps(state, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        if len(data) > SAVE_LIMIT:
            raise ValueError("The downloaded catalog exceeds its local size limit.")
        atomic_bytes(self.catalog_file, data)
        return state
