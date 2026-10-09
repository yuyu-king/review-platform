"""python -m reviewlab [--port 4317] [--data-dir ...]"""
import argparse
import os
from pathlib import Path
from .platform import Platform
from .server import WorkbenchServer

def load_env(path):
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.isidentifier():
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))

def main():
    parser = argparse.ArgumentParser(description="Review Lab local workbench")
    parser.add_argument("--port", type=int, default=4317)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent.parent / ".reviewlab")
    args = parser.parse_args()
    load_env(Path(__file__).resolve().parent.parent / ".env.local")
    platform = Platform(args.data_dir)
    server = None
    try:
        server = WorkbenchServer(("127.0.0.1", args.port), platform)
        print(f"Review Lab: http://localhost:{server.server_port}", flush=True)
        print(f"Data: {platform.store.root}", flush=True)
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.server_close()
        platform.close()

if __name__ == "__main__":
    main()
