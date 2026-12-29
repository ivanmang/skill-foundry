#!/usr/bin/env python3
"""Skills IDE web view — a tiny stdlib HTTP server over the P0–P3 engine.

Serves a split text/IR editor and a JSON API for render / parse / verify / diff.

Usage:
  python3 -m skill_foundry.ide.server [--host 0.0.0.0] [--port 8765]
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from skill_foundry.paths import ROOT
from skill_foundry.lib import diff_skill, parse_skill, render_skill, skill_verify

HERE = Path(__file__).resolve().parent
INDEX = HERE / "index.html"
SKILLS_DIR = ROOT / ".claude" / "skills"
EXAMPLES_DIR = ROOT / "docs" / "examples"


def _list_skills() -> list[dict]:
    out = []
    for d in sorted(SKILLS_DIR.iterdir()):
        if (d / "SKILL.md").is_file():
            out.append({"name": d.name, "kind": "prose"})
    for p in sorted(EXAMPLES_DIR.glob("*.skill-ir.json")):
        out.append({"name": p.stem.split(".skill-ir")[0], "kind": "ir"})
    return out


def _load(name: str) -> dict:
    sm = SKILLS_DIR / name / "SKILL.md"
    if sm.is_file():
        prose = sm.read_text(encoding="utf-8")
        parsed = parse_skill.parse_skill(prose)
        return {
            "prose": prose,
            "ir": parsed["ir"],
            "completeness": parsed["completeness"],
            "unrecovered": parsed["unrecovered"],
        }
    ep = EXAMPLES_DIR / f"{name}.skill-ir.json"
    if ep.is_file():
        ir = json.loads(ep.read_text(encoding="utf-8"))
        return {
            "prose": render_skill.render_skill(ir),
            "ir": ir,
            "completeness": "full",
            "unrecovered": [],
        }
    raise KeyError(name)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, obj, ctype: str = "application/json") -> None:
        body = (
            obj
            if isinstance(obj, bytes)
            else json.dumps(obj, ensure_ascii=False).encode()
        )
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/skills":
            self._send(200, _list_skills())
        elif path.startswith("/api/skill/"):
            name = path.split("/api/skill/", 1)[1]
            try:
                self._send(200, _load(name))
            except KeyError:
                self._send(404, {"error": f"unknown skill: {name}"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            data = self._json_body()
            if path == "/api/render":
                self._send(200, {"prose": render_skill.render_skill(data["ir"])})
            elif path == "/api/parse":
                r = parse_skill.parse_skill(data["prose"])
                self._send(
                    200,
                    {
                        "ir": r["ir"],
                        "completeness": r["completeness"],
                        "unrecovered": r["unrecovered"],
                    },
                )
            elif path == "/api/verify":
                fs = skill_verify.verify_skill(data["ir"])
                self._send(
                    200,
                    {
                        "findings": [
                            {
                                "rule": f.rule,
                                "severity": f.severity,
                                "path": f.path,
                                "message": f.message,
                            }
                            for f in fs
                        ]
                    },
                )
            elif path == "/api/diff":
                r = diff_skill.three_way(data["before"], data["after"])
                self._send(
                    200,
                    {
                        "semantic": [c.line() for c in r["semantic_changes"]],
                        "cosmetic": [c.line() for c in r["cosmetic_changes"]],
                        "prose_diff": r["prose_diff"],
                    },
                )
            else:
                self._send(404, {"error": "not found"})
        except Exception as e:  # noqa: BLE001 - surface a clean error to the UI
            self._send(400, {"error": str(e)})

    def log_message(self, *args) -> None:  # noqa: ANN002 - quiet
        pass


def main(argv: list[str]) -> int:
    host = "127.0.0.1"
    port = 8765
    if "--host" in argv:
        host = argv[argv.index("--host") + 1]
    if "--port" in argv:
        port = int(argv[argv.index("--port") + 1])
    srv = HTTPServer((host, port), Handler)
    print(f"Skills IDE on http://{host}:{port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
