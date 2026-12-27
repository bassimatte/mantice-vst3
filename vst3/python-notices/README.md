# CPython component notices

The 1.4.0 verification build uses the managed CPython 3.12.16 Apple Silicon interpreter from uv 0.13.9. Its [stripped runtime archive](https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16%2B20261110-aarch64-apple-darwin-install_only_stripped.tar.gz) has SHA-256 `2f11b8aa3726bdbd87dd9eb76568412faddf4f47e26913fa45d6a2e424972acd`.

The text files here come from the matching [full distribution](https://github.com/astral-sh/python-build-standalone/releases/download/20261110/cpython-3.12.16%2B20261110-aarch64-apple-darwin-pgo%2Blto-full.tar.zst), SHA-256 `4da072af9dbbc2557d3aabf51db553a19694f6ac61b5b7169749e4acfa5a052d`. They cover the interpreter and the components referenced by its extension metadata, including optional modules. Some optional modules are omitted from the plug-in.

To refresh these notices for another Python build, inspect `python/PYTHON.json` in the corresponding full distribution. Copy the file listed by `license_path` and every file listed by `build_info.extensions` entries under `license_paths` from the archive's `python/` directory. Verify the archive checksums against the distributor's release.
