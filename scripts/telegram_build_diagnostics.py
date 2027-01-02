"""Apply pinned Telegram 13.5 compiler fixes to the disposable build tree."""

from pathlib import Path
import re
import subprocess
import sys


def normalize_models(directory):
    # FlatBuffers field IDs determine the wire format. The Swift backend
    # reconstitutes the original lowerCamelCase properties from snake_case.
    def field(match):
        name = match[2]
        snake = re.sub("[A-Z]", lambda letter: "_" + letter[0].lower(), name)
        swift = re.sub("_([a-z])", lambda part: part[1].upper(), snake)
        if name != swift:
            raise ValueError(f"FlatBuffers field cannot round-trip: {name}")
        return match[1] + snake

    for path in directory.glob("*.fbs"):
        source = path.read_text()
        updated = re.sub(r"(?m)^([ \t]*)([a-z][a-zA-Z0-9]*)(?=\s*:)", field, source)
        if updated != source:
            path.write_text(updated)


def main():
    tree = Path(sys.argv[1]).resolve()
    patches = Path(__file__).resolve().parents[1] / "patches/diagnostics"
    paths = [patches / (group + ".patch") for group in ("generators", "media", "toolchains", "uikit", "sync")]
    # DctHuffman.mm is checked out with CRLF. Normalize only this file so
    # git can match every patch hunk strictly, including indentation.
    dct = tree / "submodules/AnimationCompression/DctHuffman/Sources/DctHuffman.mm"
    dct.write_text(dct.read_text())
    for relative in ("submodules/Sunrise/Sources/EDSunriseSet.m", "third-party/ZipArchive/Sources/SSZipArchive.m"):
        path = tree / relative
        path.write_text(re.sub(r"(?m)^[ \t]+$", "", path.read_text()))
    subprocess.run(["git", "apply", *paths], cwd=tree, check=True)
    normalize_models(tree / "submodules/TelegramCore/FlatSerialization/Models")


if __name__ == "__main__":
    main()
