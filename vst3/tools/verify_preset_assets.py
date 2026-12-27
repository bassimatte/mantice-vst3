"""Check the staged VST3 library before packaging a release."""
from hashlib import sha256
from pathlib import Path
import sys

# These nine renders are documented in AUDIO-CREDITS.md for legacy DAW projects.
LEGACY_TABLES = {
    "4a06482394306f362dea132a1e2456c5dbb6c0cd76c092b18651ed6f1e7fac74",
    "706a0dbec83089e99be206e2a181474aa2a877ef790f5df2daf489848c5f380b",
    "8afbcc2fca6506bddc9bef3315f6392a70a4da4a245b508575a42131576411fe",
    "8dc7fe09b19baeb24266906864fdbeb6c81ee6976d6de5366eea65dbe00b8301",
    "8fe6ab69faa761a3b88aaeb0cac61c9300da5fbe1816266c0c1a2fa50d308ecc",
    "96e4bac237768e93704294ec0245b1c02287545e0206b718a1c3c6c0631569e1",
    "b18c784bc449cc700992cc300db1fcdd419392c380aaa6d56bcd33eaf137eb66",
    "bf92e9bab5a4865012b15561f9cfbc763ad403c3f8e60b0f3d0636418135c4e7",
    "cefcb60e8721734850cae472775f2aada4b61773c518bbc98a4a52bf2f620c92",
}


def verify(application: Path):
    shared = application / "shared"
    tables = shared / "wavetables"
    if (application / "vst3/community.py").exists():
        raise ValueError("The retired community catalog is still in the plugin")
    if shared.is_symlink() or not shared.is_dir() or set(shared.iterdir()) != {tables}:
        raise ValueError("Only legacy wavetables belong in the plugin's shared directory")
    expected = {tables / f"{digest}.wav" for digest in LEGACY_TABLES}
    if tables.is_symlink() or not tables.is_dir() or set(tables.iterdir()) != expected:
        raise ValueError("The legacy wavetable list differs from the reviewed set")
    for path in expected:
        if path.is_symlink() or not path.is_file() or sha256(path.read_bytes()).hexdigest() != path.stem:
            raise ValueError(f"Invalid legacy wavetable: {path.name}")


if __name__ == "__main__":
    try:
        verify(Path(sys.argv[1]))
    except ValueError as exc:
        sys.exit(str(exc))
