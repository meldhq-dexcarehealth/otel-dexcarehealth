"""What a revision of this repository runs in production, and what it takes to get there.

    python3 scripts/storefront.py versions [REVISION]        {service: image} for every service built here
    python3 scripts/storefront.py changed BASE HEAD          services whose code differs between two revisions
    python3 scripts/storefront.py missing REGISTRY           {service: version} the registry does not have yet
    python3 scripts/storefront.py build SERVICE              build arguments for a service, as JSON
    python3 scripts/storefront.py builds JSON                a workflow matrix for the services in JSON
    python3 scripts/storefront.py render [REVISION]          deploy/storefront.yaml with this revision's images

A service runs the upstream image (ghcr.io/open-telemetry/demo:3.1.0-<service>) until main changes its code after the
fork point. From then on it runs this repository's build, versioned by the last commit that changed it (its folder, and
pb/ when its Dockerfile uses the protos), so a change to one service builds and rolls out only that service.
"""
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = json.loads((ROOT / 'deploy/upstream.json').read_text())
PULL = 'localhost:30502/storefront'   # how the cluster's nodes reach the team registry
# The services production runs that are built from this repository, and their Dockerfiles.
SERVICES = {name: f'src/{name}/Dockerfile' for name in (
    'ad', 'checkout', 'currency', 'email', 'flagd-ui', 'frontend', 'frontend-proxy', 'image-provider', 'kafka',
    'load-generator', 'opamp-server', 'payment', 'product-catalog', 'quote', 'recommendation', 'shipping')}
SERVICES['cart'] = 'src/cart/src/Dockerfile'


def run(*args):
    return subprocess.run(args, cwd=ROOT, check=True, capture_output=True, text=True).stdout


def env():
    values = {}
    for line in (ROOT / '.env').read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def paths(name):
    dockerfile = (ROOT / SERVICES[name]).read_text()
    return [f'src/{name}'] + (['pb'] if re.search(r'^\s*COPY\s+\.?/?pb/', dockerfile, re.M) else [])


def ours(commit):
    """Whether a commit is this repository's own, made after the fork point."""
    if not commit:
        return False
    return subprocess.run(['git', 'merge-base', '--is-ancestor', commit, UPSTREAM['fork_point']], cwd=ROOT,
                          capture_output=True).returncode != 0


def version(name, revision='HEAD'):
    commit = run('git', 'log', '-1', '--format=%H', revision, '--', *paths(name)).strip()
    return commit if ours(commit) else None


def versions(revision='HEAD'):
    return {name: f'{PULL}/{name}:{v}' if (v := version(name, revision)) else upstream(name)
            for name in SERVICES}


def upstream(name):
    return f"{UPSTREAM['image']}:{UPSTREAM['version']}-{name}"


def changed(base, head):
    files = run('git', 'diff', '--name-only', f'{base}...{head}').split()
    return [name for name in SERVICES if any(f == p or f.startswith(p + '/') for f in files for p in paths(name))]


def missing(registry):
    found = {}
    for name in SERVICES:
        v = version(name)
        if not v:
            continue
        request = urllib.request.Request(f'http://{registry}/v2/storefront/{name}/manifests/{v}', method='HEAD', headers={
            'Accept': 'application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json'})
        try:
            urllib.request.urlopen(request, timeout=10)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            found[name] = v
    return found


def build(name):
    """What docker build needs for a service: its Dockerfile, the pinned versions the demo's compose files pass it (an
    ARG named *_VERSION with a value in .env), and whether it has a test stage."""
    values, dockerfile = env(), SERVICES[name]
    text = (ROOT / dockerfile).read_text()
    args = [f'{k}={values[k]}' for k in sorted(set(re.findall(r'^\s*ARG\s+([A-Z][A-Z0-9_]*_VERSION)\b', text, re.M)))
            if k in values]
    test = bool(re.search(r'^FROM\s.+\sAS\s+test\s*$', text, re.M | re.I))
    return {'service': name, 'dockerfile': dockerfile, 'build_args': '\n'.join(args), 'test': test}


def builds(services):
    """A workflow matrix: what to build for each service named, given as a list (from changed) or a mapping to versions
    (from missing)."""
    services = json.loads(services)
    versions = services if isinstance(services, dict) else {name: '' for name in services}
    return [build(name) | {'version': v} for name, v in versions.items()]


def render(revision='HEAD'):
    text = (ROOT / 'deploy/storefront.yaml').read_text()
    for name, image in versions(revision).items():
        text = re.sub(rf'(image:\s*){re.escape(upstream(name))}(\s)', rf'\g<1>{image}\g<2>', text)
    return text


if __name__ == '__main__':
    command, *rest = sys.argv[1:]
    if command == 'render':
        print(render(*rest), end='')
    else:
        print(json.dumps({'versions': versions, 'changed': changed, 'missing': missing, 'build': build,
                          'builds': builds}[command](*rest)))
