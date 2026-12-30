#!/usr/bin/env python3
"""Writes tailscale/serve.json: the app on https://<host>.<tailnet>/ and each preview port on https://<host>.<tailnet>:<port>/.

Usage: python3 tailscale/make_serve_config.py [first_port] [count]   (defaults 3800 50, matching FACTORY_PREVIEW_PORT_*)
${TS_CERT_DOMAIN} is filled in by the Tailscale container."""
import json
import sys

first = int(sys.argv[1]) if len(sys.argv) > 1 else 3800
count = int(sys.argv[2]) if len(sys.argv) > 2 else 50
domain = "${TS_CERT_DOMAIN}"

tcp = {"443": {"HTTPS": True}}
web = {f"{domain}:443": {"Handlers": {"/": {"Proxy": "http://frontend:3000"}}}}
for port in range(first, first + count):  # previews run in the agent container
    tcp[str(port)] = {"HTTPS": True}
    web[f"{domain}:{port}"] = {"Handlers": {"/": {"Proxy": f"http://agent-server:{port}"}}}

with open("tailscale/serve.json", "w") as f:
    json.dump({"TCP": tcp, "Web": web}, f, indent=2)
    f.write("\n")
print(f"wrote tailscale/serve.json: app on 443, previews on {first}-{first + count - 1}")
