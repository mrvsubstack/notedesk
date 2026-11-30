"""Tag a Substack link so Substack's Growth sources can tell which platform and post a reader came from.

    python3 hub/tag_link.py x memory-audit
    -> https://yourname.substack.com/?utm_source=x&utm_medium=social&utm_campaign=memory-audit
    (the address comes from substack_url in config.json)

Use the tagged link wherever a link is allowed: X bio or your own reply (some schedulers strip links in X posts),
LinkedIn, Pinterest pins, Facebook, YouTube descriptions. Notes inside Substack don't need one:
Substack already counts them as "Substack Notes".
"""
import json, re, sys
from pathlib import Path
from urllib.parse import urlencode

_cfg = Path(__file__).resolve().parent.parent / "config.json"
BASE = json.loads(_cfg.read_text()).get("substack_url", "") if _cfg.exists() else ""
BASE = BASE or "https://yourname.substack.com/"


def tag(platform, campaign, base=BASE):
    slug = re.sub(r"[^a-z0-9]+", "-", campaign.lower()).strip("-")
    return base + "?" + urlencode({"utm_source": platform.lower(), "utm_medium": "social", "utm_campaign": slug})


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    print(tag(sys.argv[1], " ".join(sys.argv[2:])))
