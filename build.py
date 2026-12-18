#!/usr/bin/env python3
"""Tiny static-site generator for this site.

    python build.py            build the site into _site/
    python build.py serve      build, serve on http://localhost:8000 and rebuild on save
    python build.py serve --drafts --port 9000

Posts live in content/posts/YYYY-MM-DD-some-slug.md (Markdown + YAML front matter).
Site settings and expertise live in data/*.yml.
"""
from __future__ import annotations

import argparse
import datetime as dt
import functools
import http.server
import itertools
import re
import shutil
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from pygments.formatters import HtmlFormatter
from pygments.util import ClassNotFound

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
POSTS_DIR = CONTENT / "posts"
DATA = ROOT / "data"
TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"
OUT = ROOT / "_site"

FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
DATED_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")
WORDS_PER_MINUTE = 220


@dataclass
class Post:
    title: str
    date: dt.date
    slug: str
    html: str
    summary: str
    words: int
    tags: list[str] = field(default_factory=list)
    source: Path | None = None

    @property
    def url(self) -> str:
        return f"/writing/{self.slug}/"

    @property
    def minutes(self) -> int:
        return max(1, round(self.words / WORDS_PER_MINUTE))


def load_yaml(path: Path):
    if not path.exists():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def new_markdown() -> markdown.Markdown:
    return markdown.Markdown(
        extensions=[
            "fenced_code", "codehilite", "tables", "footnotes", "toc",
            "smarty", "attr_list", "admonition", "sane_lists",
        ],
        extension_configs={"codehilite": {"guess_lang": False, "css_class": "codehilite"}},
    )


def to_date(value, where: Path) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return dt.date.fromisoformat(value.strip())
    raise ValueError(f"{where.name}: no date (add `date: YYYY-MM-DD` or prefix the file name with it)")


def plain_text(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html)).strip()


def first_paragraph(html: str, limit: int = 220) -> str:
    m = re.search(r"<p>(.*?)</p>", html, re.S)
    text = plain_text(m.group(1)) if m else ""
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def read_post(path: Path, md: markdown.Markdown) -> tuple[Post, bool]:
    text = path.read_text(encoding="utf-8")
    m = FRONT_MATTER.match(text)
    if not m:
        raise ValueError(f"{path.name}: missing front matter (the block between --- lines at the top)")
    meta = yaml.safe_load(m.group(1)) or {}
    body = m.group(2)
    named = DATED_NAME.match(path.stem)
    if not meta.get("title"):
        raise ValueError(f"{path.name}: front matter needs a `title:`")
    md.reset()
    html = md.convert(body)
    tags = meta.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    post = Post(
        title=str(meta["title"]),
        date=to_date(meta.get("date") or (named.group(1) if named else None), path),
        slug=str(meta.get("slug") or (named.group(2) if named else path.stem)),
        html=html,
        summary=str(meta.get("summary") or first_paragraph(html)),
        words=len(re.findall(r"\w+", body)),
        tags=[str(t) for t in tags],
        source=path,
    )
    return post, bool(meta.get("draft"))


def load_posts(include_drafts: bool) -> list[Post]:
    md = new_markdown()
    posts = []
    for path in sorted(POSTS_DIR.glob("*.md")):
        if path.name.startswith("_"):
            continue  # templates / notes
        post, draft = read_post(path, md)
        if draft and not include_drafts:
            continue
        posts.append(post)
    posts.sort(key=lambda p: (p.date, p.slug), reverse=True)
    slugs = [p.slug for p in posts]
    dupes = {s for s in slugs if slugs.count(s) > 1}
    if dupes:
        raise ValueError(f"two posts share the slug(s): {', '.join(sorted(dupes))}")
    return posts


def contacts_from(site: dict) -> list[dict]:
    links = site.get("links") or {}
    out = []
    if links.get("github"):
        out.append({"label": "GitHub", "handle": "@" + links["github"], "url": f"https://github.com/{links['github']}"})
    if links.get("x"):
        out.append({"label": "X", "handle": "@" + links["x"], "url": f"https://x.com/{links['x']}"})
    if links.get("linkedin"):
        out.append({"label": "LinkedIn", "handle": "in/" + links["linkedin"], "url": f"https://www.linkedin.com/in/{links['linkedin']}"})
    if links.get("email"):
        out.append({"label": "Email", "handle": links["email"], "url": f"mailto:{links['email']}"})
    return out


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(include_drafts: bool = False) -> int:
    t0 = time.time()
    site = load_yaml(DATA / "site.yml") or {}
    expertise = load_yaml(DATA / "expertise.yml") or []
    posts = load_posts(include_drafts)

    md = new_markdown()
    about_src = CONTENT / "about.md"
    about_html = md.convert(about_src.read_text(encoding="utf-8")) if about_src.exists() else ""

    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html", "xml"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["date"] = lambda d, fmt="%d %b %Y": d.strftime(fmt)
    env.filters["pad"] = lambda n, w=2: str(n).zfill(w)
    now = dt.datetime.now(dt.timezone.utc)
    env.globals.update(
        site=site,
        contacts=contacts_from(site),
        nav=[
            {"key": "writing", "label": "Writing", "url": "/writing/"},
            {"key": "work", "label": "Work", "url": "/work/"},
            {"key": "about", "label": "About", "url": "/about/"},
        ],
        year=now.year,
        build_id=now.strftime("%Y%m%d%H%M%S"),
        now=now,
    )

    def render(template: str, dest: str, **ctx) -> None:
        ctx.setdefault("kind", "")
        ctx.setdefault("page_title", None)
        ctx.setdefault("page_description", None)
        ctx.setdefault("canonical", "/" + dest.removesuffix("index.html"))
        write(OUT / dest, env.get_template(template).render(**ctx))

    if OUT.exists():
        assert OUT.parent == ROOT and OUT.name == "_site"
        shutil.rmtree(OUT)
    shutil.copytree(STATIC, OUT / "static")
    try:
        formatter = HtmlFormatter(style=site.get("code_style", "gruvbox-dark"))
    except ClassNotFound:
        formatter = HtmlFormatter(style="monokai")
    write(OUT / "static/css/code.css", formatter.get_style_defs(".codehilite"))
    write(OUT / ".nojekyll", "")

    years = [(y, list(g)) for y, g in itertools.groupby(posts, key=lambda p: p.date.year)]
    render("index.html", "index.html", kind="home", posts=posts[:6], total=len(posts))
    render("writing.html", "writing/index.html", kind="writing", years=years, total=len(posts),
           page_title="Writing")
    for i, post in enumerate(posts):
        newer = posts[i - 1] if i > 0 else None
        older = posts[i + 1] if i + 1 < len(posts) else None
        render("post.html", f"writing/{post.slug}/index.html", kind="writing", post=post,
               number=len(posts) - i, newer=newer, older=older,
               page_title=post.title, page_description=post.summary)
    render("about.html", "about/index.html", kind="about", about_html=about_html,
           page_title="About")
    render("work.html", "work/index.html", kind="work",
           expertise=expertise, page_title="Work")
    render("404.html", "404.html", kind="404", page_title="Not found", canonical="/404.html")
    render("feed.xml", "feed.xml", posts=posts[:20], updated=(posts[0].date if posts else now.date()))
    pages = ["/", "/writing/", "/work/", "/about/"] + [p.url for p in posts]
    render("sitemap.xml", "sitemap.xml", pages=pages)

    print(f"built {len(posts)} post(s) into {OUT.relative_to(ROOT)}/ in {time.time() - t0:.2f}s")
    return len(posts)


def snapshot() -> dict[Path, float]:
    files = {}
    for base in (CONTENT, DATA, TEMPLATES, STATIC):
        for p in base.rglob("*"):
            if p.is_file():
                files[p] = p.stat().st_mtime
    return files


def serve(port: int, include_drafts: bool) -> None:
    build(include_drafts)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def send_error(self, code, message=None, explain=None):
            page = OUT / "404.html"
            if code == 404 and page.exists():
                body = page.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                super().send_error(code, message, explain)

        def log_message(self, fmt, *args):
            pass

    def watch():
        seen = snapshot()
        while True:
            time.sleep(1)
            current = snapshot()
            if current != seen:
                seen = current
                try:
                    build(include_drafts)
                except Exception as exc:  # keep serving the last good build
                    print(f"build failed: {exc}", file=sys.stderr)

    threading.Thread(target=watch, daemon=True).start()
    handler = functools.partial(Handler, directory=str(OUT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"serving http://localhost:{port}/  (Ctrl+C to stop, rebuilds on save)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="build", choices=["build", "serve"])
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--drafts", action="store_true", help="include posts marked draft: true")
    args = ap.parse_args()
    if args.command == "serve":
        serve(args.port, args.drafts)
    else:
        build(args.drafts)


if __name__ == "__main__":
    main()
