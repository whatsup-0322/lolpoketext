"""Produce a Windows zip with an explicit allowlist, excluding all player data."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parent
dist = root / "dist"
files = [dist / "loltext.exe", dist / "window.bat", *sorted((dist / "_internal").rglob("*"))]
archive = dist / "loltext-windows.zip"
with ZipFile(archive, "w", ZIP_DEFLATED) as z:
    for path in files:
        if path.is_file():
            z.write(path, "loltext/" + path.relative_to(dist).as_posix())
    z.write(root / "README.md", "loltext/README.md")
with ZipFile(archive) as z:
    if z.testzip() or any("match_data.db" in name for name in z.namelist()):
        raise RuntimeError("Unexpected release content")
    if z.read("loltext/loltext.exe") != (dist / "loltext.exe").read_bytes():
        raise RuntimeError("Incorrect executable")
    print("Verified", len(z.namelist()), "release files")
