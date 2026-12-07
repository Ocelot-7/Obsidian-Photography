#!/usr/bin/env python3
"""Envoie un dossier de photos sur Cloudinary et liste les identifiants obtenus.

La clé est lue dans ~/.cloudinary.env (ligne CLOUDINARY_URL=cloudinary://KEY:SECRET@CLOUD),
jamais affichée. Chaque photo garde son nom : dossier/IMGL5003.jpg -> <prefixe>/IMGL5003.
Une photo déjà présente n'est pas remplacée (overwrite=false).

  python3 tools/upload-cloudinary.py <dossier local> <prefixe cloudinary> [--limit N]

Exemple :
  python3 tools/upload-cloudinary.py ".../Vietnam tri site/people" vietnam/people

Les identifiants sont écrits dans tools/uploads/<prefixe avec des tirets>.json, dans l'ordre des noms.
"""
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

ENV = os.path.expanduser("~/.cloudinary.env")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")


def credentials():
    text = open(ENV, encoding="utf-8").read()
    m = re.search(r"cloudinary://(\d+):([A-Za-z0-9_-]+)@([\w-]+)", text)
    if not m:
        sys.exit(f"Clé introuvable ou mal écrite dans {ENV}")
    return m.groups()


def sign(params, secret):
    base = "&".join(f"{k}={params[k]}" for k in sorted(params))
    return hashlib.sha1((base + secret).encode()).hexdigest()


def multipart(fields, path):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    name = os.path.basename(path)
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n".encode()
    )
    parts.append(open(path, "rb").read())
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def upload(path, prefix, creds):
    key, secret, cloud = creds
    stem = os.path.splitext(os.path.basename(path))[0]
    params = {
        "public_id": f"{prefix}/{stem}",
        "asset_folder": prefix,
        "overwrite": "false",
        "timestamp": str(int(time.time())),
    }
    fields = dict(params, api_key=key, signature=sign(params, secret))
    body, ctype = multipart(fields, path)
    req = urllib.request.Request(
        f"https://api.cloudinary.com/v1_1/{cloud}/image/upload",
        data=body, headers={"Content-Type": ctype}, method="POST",
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.load(r)
            return {"file": os.path.basename(path), "id": res["public_id"],
                    "w": res.get("width"), "h": res.get("height"),
                    "existing": bool(res.get("existing"))}
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code < 500:
                return {"file": os.path.basename(path), "error": f"{e.code} {msg}"}
        except (urllib.error.URLError, TimeoutError) as e:
            msg = str(e)
        time.sleep(2 * (attempt + 1))
    return {"file": os.path.basename(path), "error": msg}


def main():
    args, limit = sys.argv[1:], None
    if "--limit" in args:
        i = args.index("--limit")
        limit = int(args[i + 1])
        del args[i:i + 2]
    if len(args) != 2:
        sys.exit(__doc__)
    folder, prefix = args[0], args[1].strip("/")
    files = sorted(f for f in os.listdir(folder) if f.lower().endswith((".jpg", ".jpeg")))[:limit]
    creds = credentials()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda f: upload(os.path.join(folder, f), prefix, creds), files))
    ok = [r for r in results if "id" in r]
    bad = [r for r in results if "error" in r]
    os.makedirs(OUT, exist_ok=True)
    out = os.path.join(OUT, prefix.replace("/", "-") + ".json")
    if limit is None:
        json.dump(results, open(out, "w"), indent=1)
    print(f"{prefix} : {len(ok)} envoyées ({sum(r['existing'] for r in ok)} déjà là), {len(bad)} erreurs")
    for r in bad:
        print("  ERREUR", r["file"], r["error"])
    if limit is not None:
        for r in ok:
            print("  ", r["id"], r["w"], "x", r["h"])
    else:
        print("  ->", out)


if __name__ == "__main__":
    main()
