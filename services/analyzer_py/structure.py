import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PARSER_VERSION = 'ua-17550efd-adapter-0.3.0'


def parse_sources(sources, repo_name, commit, previous=None):
    """Analyze immutable source text, reusing only version/content-equal results."""
    node = os.environ.get('REPO_NODE') or shutil.which('node')
    if not node:
        raise RuntimeError('Node.js is required for the Understand-Anything analyzer')
    request = {'files': [{'path': p, 'content': text} for p, text in sources.items()],
               'repo_name': repo_name, 'commit': commit, 'previous': previous or {}}
    result = subprocess.run([node, str(ROOT/'services/analyzer-ts/parser.mjs')],
                            input=json.dumps(request), text=True, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError('Understand-Anything analyzer failed: '+result.stderr[-1200:])
    parsed = json.loads(result.stdout)
    if parsed['parser_version'] != PARSER_VERSION:
        raise RuntimeError('Parser adapter version mismatch')
    return parsed
