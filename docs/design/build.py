"""Make each preview a single file that opens anywhere: python docs/design/build.py ASSETS OUTPUT

ASSETS holds covers/APPID.jpg and fonts/NAME.woff2. Covers belong to their publishers, so they are
not kept in the repo.
"""
import base64
import re
import sys
from pathlib import Path

here, assets, out = Path(__file__).parent, Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
shared = (here / "art.js").read_text() + (here / "data.js").read_text()


def data(path: Path, kind: str) -> str:
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


covers = ",".join(f'{f.stem}:"{data(f, "image/jpeg")}"' for f in sorted((assets / "covers").glob("*.jpg")))
for page in sorted(here.glob("[0-9]-*.html")):
    text = page.read_text()
    text = text.replace("/*SHARED*/", f"const COVER={{{covers}}};\n{shared}")
    text = re.sub(r"font\(([\w-]+)\)", lambda m: f'url({data(assets / "fonts" / (m[1] + ".woff2"), "font/woff2")})', text)
    (out / page.name).write_text(text)
    print(out / page.name, len(text) // 1024, "KB")
