"""Create the Windows and source ZIPs from the local release build."""

import argparse
import re
import sys
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ("README.md", "LICENSE")
SOURCE = (*PUBLIC, "AGENTS.md", "app.py", "Launch.bat", "Build.bat", ".gitignore", "requirements.txt",
          "requirements-build.txt", "requirements-mcp.txt")


def tree(folder):
    return (path for path in folder.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts)


def licenses(archive):
    prefix = "MigrationCheck/third-party-licenses/"
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        archive.write(python_license, prefix + "Python-LICENSE.txt")
    packages = (ROOT / "requirements.txt").read_text() + "\n" + (ROOT / "requirements-build.txt").read_text()
    for line in packages.splitlines():
        if "==" not in line:
            continue
        name = line.split("==", 1)[0]
        package = metadata.distribution(name)
        for entry in package.files or ():
            if (re.match(r"^(license|licence|copying|notice)(?:[. _-]|$)", entry.name, re.I)
                    and package.locate_file(entry).is_file()):
                archive.write(package.locate_file(entry), prefix + name + "/" + str(entry).replace("\\", "/"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    dist = parser.parse_args().dist
    runtime = dist / "MigrationCheck"
    if not (runtime / "MigrationCheck.exe").is_file():
        raise SystemExit("Run Build.bat before packaging.")
    with ZipFile(dist / "MigrationCheck-Windows-x64.zip", "w", ZIP_DEFLATED, compresslevel=6) as archive:
        for path in tree(runtime):
            archive.write(path, "MigrationCheck/" + path.relative_to(runtime).as_posix())
        for name in PUBLIC:
            archive.write(ROOT / name, "MigrationCheck/" + name)
        skill = "skills/canonicalization-rules/SKILL.md"
        archive.write(ROOT / skill, "MigrationCheck/" + skill)
        for path in tree(ROOT / "agent"):
            if path.suffix in (".md", ".json"):
                archive.write(path, "MigrationCheck/" + path.relative_to(ROOT).as_posix())
        licenses(archive)
    with ZipFile(dist / "MigrationCheck-Source.zip", "w", ZIP_DEFLATED) as archive:
        for name in SOURCE:
            archive.write(ROOT / name, "MigrationCheck-Source/" + name)
        for folder in ("migration_check", "agent", "skills", "tests", "scripts"):
            for path in tree(ROOT / folder):
                archive.write(path, "MigrationCheck-Source/" + path.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    main()
