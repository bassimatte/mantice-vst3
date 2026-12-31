"""Populate a built macOS VST3 bundle with its relocatable Python and MANTICE data."""
from __future__ import annotations

import argparse
from importlib.metadata import distributions
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent

def copy_tree(source, destination, extra_ignores=()):
    shutil.copytree(source, destination, dirs_exist_ok=True, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", *extra_ignores))

def stage_notices(resources, sdk, python_home, packages):
    notices = resources / "Notices"
    notices.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", notices / "Bassimat Software License.txt")
    codecs = ROOT / "docs/browser-audio/codecs"
    shutil.copy2(codecs / "encoder-source.tar.gz", notices)
    for item in ("NATIVE-CODECS.md", "native-sources.tar.gz", "requirements.txt"):
        shutil.copy2(ROOT / "vst3" / item, notices / item)
    shutil.copy2(ROOT / "AUDIO-CREDITS.md", notices / "AUDIO-CREDITS.md")
    shutil.copy2(ROOT / "vst3/THIRD_PARTY_NOTICES.md", notices / "Third-party notices.md")
    shutil.copy2(sdk / "LICENSE.txt", notices / "Steinberg VST3 SDK.txt")
    shutil.copy2(ROOT / "docs/browser-audio/codecs/NOTICES.txt", notices / "Browser codec notices.txt")
    license_file = python_home / "lib/python3.12/LICENSE.txt"
    if not license_file.is_file():
        raise ValueError(f"Missing CPython license: {license_file}")
    shutil.copy2(license_file, notices / "CPython.txt")

    components = notices / "Python runtime"
    if components.exists():
        shutil.rmtree(components)
    copy_tree(ROOT / "vst3/python-notices", components)

    package_notices = notices / "Python packages"
    if package_notices.exists():
        shutil.rmtree(package_notices)
    package_notices.mkdir()
    for metadata in sorted(packages.glob("*.dist-info")):
        destination = package_notices / metadata.name
        destination.mkdir()
        for source in sorted(metadata.iterdir()):
            if source.name == "METADATA" or source.name.lower().startswith(
                    ("license", "copying", "notice", "authors")):
                target = destination / source.name
                if source.is_dir():
                    copy_tree(source, target)
                elif source.is_file():
                    shutil.copy2(source, target)


def stage(bundle, sdk, site, signing_identity):
    resources = bundle / "Contents/Resources"
    if not (bundle / "Contents/MacOS/MANTICE").is_file():
        raise ValueError(f"Build MANTICE before staging {bundle}")
    runtime = resources / "Python"
    application = resources / "Mantice"
    for path in (runtime, application):
        if path.exists():
            shutil.rmtree(path)

    python_home = Path(sys.base_prefix)
    (runtime / "bin").mkdir(parents=True)
    shutil.copy2(python_home / "bin/python3.12", runtime / "bin/python3.12")
    library = runtime / "lib/python3.12"
    copy_tree(python_home / "lib/python3.12", library,
              ("site-packages", "ensurepip", "idlelib", "tkinter", "turtledemo", "test",
               "_tkinter*.so", "_test*.so"))
    packages = library / "site-packages"
    packages.mkdir()
    # Read wheel records so stage also works when CMake/Ninja are in this venv.
    requirements = {
        line.split("==")[0].lower().replace("_", "-")
        for line in (ROOT / "vst3/requirements.txt").read_text().splitlines() if "==" in line
    }
    installed = set()
    for dist in distributions(path=[str(site)]):
        name = dist.metadata["Name"].lower().replace("_", "-")
        if name not in requirements:
            continue
        installed.add(name)
        for record in dist.files:
            if ".." in record.parts or record.suffix == ".pyc" or "__pycache__" in record.parts:
                continue
            if len(record.parts) > 1 and record.parts[1] in ("tests", "test", "testing"):
                # numpy.testing is part of the SciPy import path.
                if record.parts[:2] != ("numpy", "testing"):
                    continue
            source = Path(dist.locate_file(record))
            if source.is_file():
                target = packages / record
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    if missing := requirements - installed:
        raise ValueError("Missing runtime packages: " + ", ".join(sorted(missing)))

    # Keep the audio assets referenced by older DAW projects without bundling the public presets.
    for relative in ("engine", "presets", "samples", "shared/wavetables", "documentation/browser_audio_reference",
                     "docs/browser-audio/codecs"):
        # Do not distribute local imports, cached downloads or acquisition scripts.
        exclusions = ("*.py", "freesound_cache", "local") if relative == "samples" else ()
        copy_tree(ROOT / relative, application / relative, exclusions)
    (application / "vst3").mkdir(parents=True)
    for source in (ROOT / "vst3").iterdir():
        if source.suffix in (".py", ".js", ".def") and source.name != "stage.py":
            shutil.copy2(source, application / "vst3" / source.name)
    shutil.copy2(ROOT / "AUDIO-CREDITS.md", application / "AUDIO-CREDITS.md")
    shutil.copy2(ROOT / "README.md", application / "README.md")
    shutil.copy2(ROOT / "LICENSE", application / "LICENSE")
    if (resources / "moduleinfo.json").is_file():
        subprocess.run(["codesign", "--remove-signature", str(resources / "moduleinfo.json")],
                       check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    stage_notices(resources, sdk, python_home, packages)
    for binary in [runtime / "bin/python3.12", *library.rglob("*.so"), *library.rglob("*.dylib")]:
        subprocess.run(["codesign", "--force", "--sign", signing_identity, str(binary)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["codesign", "--force", "--sign", signing_identity, str(bundle)], check=True)
    print(bundle)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--site", type=Path, default=Path(sys.prefix) / "lib/python3.12/site-packages")
    parser.add_argument("--identity", default="-")
    args = parser.parse_args()
    stage(args.bundle.resolve(), args.sdk.resolve(), args.site.resolve(), args.identity)
