"""github commits across all my repos (default branch only, no merges).

keyed by sha so a commit in a fork isn't counted twice. fetches the whole history
every time because github filters by commit date, so late pushes would get missed
"""

import os

import httpx

NAME = "GitHub"
API = "https://api.github.com"


def missing():
    if not (os.getenv("GITHUB_USERNAME") and os.getenv("GITHUB_TOKEN")):
        return "Add GITHUB_USERNAME and GITHUB_TOKEN to .env"


def pages(client, url, params, skip=()):
    while url:
        response = client.get(url, params=params)
        limited = response.headers.get("x-ratelimit-remaining") == "0" or "retry-after" in response.headers
        if response.status_code in skip and not limited:  # repo we can't read
            return
        response.raise_for_status()
        yield from response.json()
        url = response.links.get("next", {}).get("url")
        params = None  # already in the next link


def convert(repo_name, commits):
    return [{
        "external_id": commit["sha"],
        "started_at": commit["commit"]["author"]["date"],
        "kind": "commit",
        "title": commit["commit"]["message"].split("\n")[0][:200],
        "data": {"repo": repo_name},
    } for commit in commits if len(commit["parents"]) < 2]


def fetch(since):
    headers = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}
    params = {"author": os.environ["GITHUB_USERNAME"], "per_page": 100}
    events = []
    with httpx.Client(headers=headers, timeout=30) as client:
        repos = pages(client, f"{API}/user/repos",
                      {"affiliation": "owner,collaborator,organization_member", "per_page": 100})
        for repo in list(repos):
            name = repo["full_name"]
            # 409 = empty repo, 403/404/451 = blocked. skip it and carry on
            events += convert(name, pages(client, f"{API}/repos/{name}/commits", params, skip=(403, 404, 409, 451)))
    return [], events
