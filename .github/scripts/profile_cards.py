"""Render terminal cards from the public default branches of Ruben's repositories."""
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
import json
import os
import random
import subprocess
import tempfile
import textwrap
from xml.etree import ElementTree as ET

USER = "rubencoto"
OUT = Path("metrics")
NOW = datetime.now(timezone.utc)
LANG = {".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
        ".jsx": "JavaScript", ".py": "Python", ".cs": "C#", ".css": "CSS",
        ".html": "HTML", ".sql": "SQL", ".ps1": "PowerShell", ".sh": "Shell",
        ".yml": "YAML", ".yaml": "YAML", ".md": "Markdown", ".json": "JSON"}
env = dict(os.environ, PYTHONIOENCODING="utf-8", GH_PAGER="cat")

def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, env=env).decode("utf-8", "replace")

def api(path):
    return json.loads(run("gh", "api", path))

def card(key, command, rows):
    height = 65 + len(rows) * 25
    body = [f'<svg xmlns="http://www.w3.org/2000/svg" width="720" height="{height}" viewBox="0 0 720 {height}" role="img">',
            f'<title>{escape(command)}</title><rect width="100%" height="100%" rx="9" fill="#101715"/>',
            '<g font-family="Consolas,monospace" font-size="15">',
            f'<text x="20" y="30" fill="#80dda4">$ {escape(command)}</text>']
    for i, row in enumerate(rows):
        body.append(f'<text x="20" y="{62+i*25}" fill="#d6dfd8" xml:space="preserve">{escape(row)}</text>')
    body.append("</g></svg>")
    xml = "\n".join(body)
    ET.fromstring(xml)
    (OUT / f"{key}.svg").write_text(xml, encoding="utf8")

def scale_calendar():
    source = (OUT / "isocalendar.svg").read_text(encoding="utf8")
    root = ET.fromstring(source)
    if "viewBox" not in root.attrib:
        size = f'0 0 {int(root.attrib["width"])} {int(root.attrib["height"])}'
        source = source.replace("<svg ", f'<svg viewBox="{size}" ', 1)
    (OUT / "calendar-wide.svg").write_text(source, encoding="utf8")


def main():
    scale_calendar()
    repos = [r for r in api(f"users/{USER}/repos?per_page=100") if not r["fork"] and not r["private"]]
    clock, days, languages = Counter(), Counter(), Counter()
    added = removed = 0
    seen = set()
    rng = random.Random(NOW.date().isoformat())
    with tempfile.TemporaryDirectory() as tmp:
        for repo in repos:
            if repo["size"] == 0:
                continue
            name = repo["name"]
            path = Path(tmp) / name
            run("git","clone","-q","--bare","--single-branch",repo["clone_url"],str(path))
            if name == "ExosBank":
                paths = run("git","ls-tree","-r","--name-only","HEAD","ClientApp/src/components/client",cwd=path).splitlines()
                files = sorted(p for p in paths if p.endswith(".tsx"))
                if files:
                    src = rng.choice(files)
                    lines = run("git","show","HEAD:"+src,cwd=path).splitlines()
                    start = next((i for i,v in enumerate(lines) if v.lstrip().startswith(("export function","export default","function "))),0)
                    excerpt = [part for v in lines[start:start+6] for part in (textwrap.wrap(v.expandtabs(2),70,replace_whitespace=False) or [""])]
                    card("code",name+" / "+Path(src).name,excerpt)
            if name == USER:  # Exclude daily generated metrics and profile edits.
                continue
            commits = api(f"repos/{USER}/{name}/commits?author={USER}&since={(NOW-timedelta(days=30)).strftime('%Y-%m-%dT%H:%M:%SZ')}&per_page=100")
            while len(commits) and len(commits)%100==0:
                page = len(commits)//100+1
                extra = api(f"repos/{USER}/{name}/commits?author={USER}&since={(NOW-timedelta(days=30)).strftime('%Y-%m-%dT%H:%M:%SZ')}&per_page=100&page={page}")
                if not extra:
                    break
                commits.extend(extra)
            for c in commits:
                sha = c["sha"]
                if sha in seen or len(c["parents"])>1:
                    continue
                seen.add(sha)
                local = datetime.fromisoformat(c["commit"]["author"]["date"].replace("Z","+00:00")).astimezone(timezone(timedelta(hours=-6)))
                clock[local.hour]+=1
                days[local.strftime("%A")]+=1
                changes=run("git","diff-tree","--no-commit-id","--numstat","--root","-r","--no-renames",sha,cwd=path)
                for line in changes.splitlines():
                    a,d,file=line.split("\t",2)
                    if not a.isdigit() or not d.isdigit():
                        continue
                    added+=int(a)
                    removed+=int(d)
                    lang=LANG.get(Path(file).suffix.lower())
                    if lang:
                        languages[lang]+=int(a)+int(d)
    period="Last 30 days · public projects · non-merge commits"
    card("languages","git diff --stat", [period]+[f"{k:<14} {v:>9,} lines changed" for k,v in languages.most_common(6)] if languages else [period,"No recognized file types changed."])
    card("lines","git log --numstat",[period,f"+ {added:,} lines added",f"- {removed:,} lines removed"])
    rows=[period,f"{len(seen)} commits"]
    if days:
        rows += [f"Most active day   {days.most_common(1)[0][0]}",f"Peak local hour   {clock.most_common(1)[0][0]:02d}:00 (Costa Rica)"]
    card("habits","git log --date=local",rows)
    # Traffic requires access beyond a repository-scoped Actions token.
    if os.getenv("READ_TRAFFIC")=="1":
        views=[api(f"repos/{USER}/{r['name']}/traffic/views") for r in repos]
        dates=[day["timestamp"][:10] for v in views for day in v["views"]]
        period=f"{min(dates)} to {max(dates)}" if dates else "Previous 14 days"
        card("traffic","traffic --public-repositories",[period,f"{sum(v['count'] for v in views):,} page views across {len(repos)} public repositories"])
    stars=api(f"users/{USER}/starred?per_page=5")
    card("stars","gh star list",[s["full_name"][:70] for s in stars] or ["No public stars yet."])
if __name__=="__main__":
    main()
