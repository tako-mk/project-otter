"""Export only public UI assets for public_html; no server source, env or credentials."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"


def validate_api_url(value):
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("APIのURL形式を確認してください。") from None
    if (parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or "\\" in value
            or (parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"))):
        raise ValueError("APIにはHTTPSのURLを指定してください。開発用localhostのHTTPは使用できます。")
    return value.rstrip("/")


def export_site(output, api_base="", *, php_proxy=False, backend_port=18421):
    api_base = validate_api_url(api_base)
    if php_proxy and api_base: raise ValueError("PHP中継とAPIの直接URLは同時に指定できません。")
    if not 1024 <= backend_port <= 65535: raise ValueError("内部ポートは1024〜65535にしてください。")
    files = {}
    for source in FRONTEND.iterdir():
        if source.suffix in (".js", ".css") and source.name not in ("sw.js", "site-config.js"):
            files["assets/" + source.name] = source.read_bytes()
    for name in ("main-icon-cropped.png", "app-icon-180.png", "app-icon-192.png", "app-icon-512.png"):
        files["assets/images/" + name] = (FRONTEND / "images" / name).read_bytes()
    files["assets/offline.html"] = (FRONTEND / "offline.html").read_bytes()
    config = {"siteMode": "static", "apiBaseUrl": api_base}
    if php_proxy:
        config["apiProxy"] = "php"
        files["api.php"] = (ROOT / "deploy" / "api.php").read_text(encoding="utf-8").replace("const SUPPORTTER_BACKEND_PORT = 18421;", "const SUPPORTTER_BACKEND_PORT = " + str(backend_port) + ";").encode("utf-8")
    files["assets/site-config.js"] = ('"use strict";\nwindow.supportterConfig = Object.freeze(' + json.dumps(config, ensure_ascii=True) + ');\n').encode()
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    html = html.replace("/ui/assets/", "./assets/").replace('href="/ui/manifest.webmanifest"', 'href="./manifest.webmanifest"').replace('href="/ui"', 'href="./"')
    html = re.sub(r'<a href="/docs"[^>]*>.*?</a>', "", html)
    for name, content in files.items():
        if name.endswith((".js", ".css")):
            html = re.sub(r"\./" + re.escape(name) + r'(?:\?v=[^"\s]*)?', "./" + name + "?v=" + hashlib.sha256(content).hexdigest()[:12], html)
    files["index.html"] = html.encode("utf-8")
    manifest = json.loads((FRONTEND / "manifest.webmanifest").read_text(encoding="utf-8"))
    manifest.update(id="./", start_url="./", scope="./")
    for icon in manifest["icons"]:
        icon["src"] = icon["src"].replace("/ui/assets/", "./assets/")
    files["manifest.webmanifest"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    files["sw.js"] = (FRONTEND / "sw.js").read_bytes()
    output = Path(output)
    if output.is_symlink():
        raise ValueError("出力先にシンボリックリンクは使用できません。")
    if output.exists():
        extras = [path for path in output.rglob("*") if path.is_file() and path.relative_to(output).as_posix() not in files]
        if extras or any(path.is_symlink() for path in output.rglob("*")):
            raise ValueError("出力先に公開用以外のファイルがあります。新しい空の出力先を指定してください。")
    for relative, content in files.items():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return files


def main():
    parser = argparse.ArgumentParser(description="public_html配置用の画面ファイルだけを書き出します。")
    parser.add_argument("--api-base-url", default="", help="APIのHTTPS URL。省略時はログイン無効の画面確認用です。")
    parser.add_argument("--php-proxy", action="store_true", help="同じサーバー内のFastAPIへPHPから中継します。")
    parser.add_argument("--backend-port", type=int, default=18421)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "public_html" / "supportter")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "dist") or output == ROOT / "dist":
        parser.error("出力先はプロジェクトのdist配下のサブフォルダーにしてください。public_htmlへ直接書き込む処理ではありません。")
    try:
        files = export_site(output, args.api_base_url, php_proxy=args.php_proxy, backend_port=args.backend_port)
    except ValueError as error:
        parser.error(str(error))
    archive = output.parent / (output.name + ".zip")
    with ZipFile(archive, "w", ZIP_DEFLATED) as package:
        for name, content in files.items():
            package.writestr(output.name + "/" + name, content)
    print("Exported public UI files:", len(files))
    print("Output:", output)
    print("Archive:", archive)
    print("API configured:", bool(args.api_base_url or args.php_proxy))
    if not args.api_base_url and not args.php_proxy:
        print("Review bundle only: login disabled until API URL is configured.")


if __name__ == "__main__":
    main()
