"""The per-user preset library shared by MANTICE plug-in instances."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3

from .program import MAX_STATE, engine_params, pack, unpack

PRESET_PATH = "my-presets/"


def _preset_id(path):
    match = re.fullmatch(PRESET_PATH + r"([1-9][0-9]{0,17})", path)
    if not match:
        raise ValueError("Invalid preset path.")
    return int(match[1])


def _entry(preset_id, name):
    return {"path": PRESET_PATH + str(preset_id), "name": name,
            "source": "local", "category": "local", "tags": []}


@contextmanager
def _library():
    database = Path(os.environ["MANTICE_VST3_DATA"]) / "My Presets.sqlite3"
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS presets (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            patch TEXT NOT NULL
        )""")
        yield db


def list_presets():
    with _library() as db:
        return [_entry(preset_id, name) for preset_id, name in db.execute(
            "SELECT id, name FROM presets ORDER BY name COLLATE NOCASE, id")]


def load_preset(path):
    with _library() as db:
        row = db.execute("SELECT patch FROM presets WHERE id = ?", (_preset_id(path),)).fetchone()
    if row is None:
        raise ValueError("This saved preset is unavailable.")
    return unpack(json.loads(row[0]))


def save_preset(data):
    raw_name = data["name"]
    if not isinstance(raw_name, str):
        raise ValueError("Enter a preset name.")
    name = raw_name.strip()
    if not 1 <= len(name) <= 120 or any(not char.isprintable() for char in name):
        raise ValueError("Enter a preset name of 1–120 characters.")
    params = {**data["params"], "name": name}
    seed = data["seed"]
    if type(seed) is not int or not 0 <= seed <= 0x7FFFFFFF or type(data["seedLocked"]) is not bool:
        raise ValueError("Invalid preset seed.")
    engine_params(params)
    patch = json.dumps(pack({"params": params, "seed": seed, "seedLocked": data["seedLocked"]}),
                       ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(patch.encode()) > MAX_STATE:
        raise ValueError("This preset is too large to save.")
    with _library() as db:
        if "path" in data:
            preset_id = _preset_id(data["path"])
            updated = db.execute("UPDATE presets SET name = ?, patch = ? WHERE id = ?", (name, patch, preset_id))
            if updated.rowcount != 1:
                raise ValueError("This saved preset is unavailable.")
        else:
            preset_id = db.execute("INSERT INTO presets (name, patch) VALUES (?, ?)", (name, patch)).lastrowid
    return _entry(preset_id, name)
