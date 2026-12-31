"""The code of both versions of the model, at the commits of frozen.json.

python tools/terrain_model/fetch.py FOLDER
"""

import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path


def main() -> None:
    frozen = json.loads((Path(__file__).resolve().parent / "frozen.json").read_text())
    target = Path(sys.argv[1])
    target.mkdir()
    for name in ("v2", "v3"):
        code = frozen["code"][name]
        address = f"https://codeload.github.com/{code['repo']}/tar.gz/{code['commit']}"
        with urllib.request.urlopen(address, timeout=300) as answer:
            body = answer.read()
        with tarfile.open(fileobj=io.BytesIO(body)) as archive:
            tops = {member.name.split("/")[0] for member in archive.getmembers()}
            if len(tops) != 1:
                raise SystemExit(f"{name}: the archive has {len(tops)} folders, expected 1")
            archive.extractall(target, filter="data")
        (target / tops.pop()).rename(target / name)
        (target / name / ".commit").write_text(code["commit"])
        print(name, code["commit"], flush=True)


if __name__ == "__main__":
    main()
