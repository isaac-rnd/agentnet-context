"""Replay discovery over three pinned public source releases via actual stdio MCP."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentnet.store import sync

SLUG_TEST = "96a2fb00cb9a225c473cd0bcfab01286f16d47b51368a986a250e00a50ddcc92"
PROJECTS = {
    "humanize-4.11.0": ("e66f36020a2d5a974c504bd2555cf770621dbdbb6d82f94a6857c0b1ea2608be",
                        "naturalsize format bytes suffix", "naturalsize"),
    "more-itertools-10.5.0": ("5482bfef7849c25dc3c6dd53a6173ae4795da2a41a80faea6700d9f5846c5da6",
                               "chunked strict iterable shorter", "chunked"),
    "python-slugify-8.0.4": ("59202371d1d05b54a9e7720c5e038f928f45daaffe41dd10822f3907b937c856",
                              "slugify separator stopwords replacements", "slugify"),
}


def unpack(directory, name, work):
    archive = directory / (name + ".tar.gz")
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PROJECTS[name][0]:
        raise ValueError("Wrong source archive for " + name)
    with tarfile.open(archive) as f:
        f.extractall(work, filter="data")
    return work / name


async def probe(directory, name, show=False):
    _, query, target = PROJECTS[name]
    with TemporaryDirectory() as folder:
        base = Path(folder)
        root = unpack(directory, name, base)
        manifest = base / "project.json"
        manifest.write_text(json.dumps(dict(root=str(root), allow_folder=True)))
        meta = sync(manifest)
        params = StdioServerParameters(command=sys.executable,
            args=["-m","agentnet","-c",str(manifest),"serve"], cwd=str(ROOT))
        metrics = dict(project=name, nodes=meta["nodes"], calls=0, response_bytes=0, rank=None)
        async with stdio_client(params) as (r,w), ClientSession(r,w) as client:
            await client.initialize()

            async def call(tool, **args):
                result = await client.call_tool(tool,args)
                if result.isError:
                    raise ValueError("MCP call failed")
                raw = result.content[0].text
                metrics["calls"] += 1
                metrics["response_bytes"] += len(raw.encode())
                return json.loads(raw)

            found = await call("find_context", query=query, budget=3000)
            ids = [row["id"] for row in found["evidence"]]
            if show:
                print(name, ids[:6], file=sys.stderr)
            for position, key in enumerate(ids, 1):
                if not key.endswith("#"+target):
                    continue
                metrics.update(rank=position, symbol=key)
                while key:
                    entry = await call("inspect_evidence", key=key, snapshot=found["snapshot"], budget=5000)
                    if show:
                        print(entry["record"]["body"], file=sys.stderr)
                    key = entry["next_in_source"]
                    if key and "#"+target+"/" not in key:
                        break
                break
        return metrics


async def main(args):
    print(json.dumps([await probe(args.directory, name, args.show) for name in PROJECTS], indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--show", action="store_true", help="Show source excerpts locally on stderr")
    asyncio.run(main(parser.parse_args()))
