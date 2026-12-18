# Theatre of Sand

An anonymous stage for writing about life, in scenes, monologues and intermissions.

A small Python script (`build.py`) turns Markdown into a static site. On every
push to `main`, GitHub Actions builds it and deploys it to GitHub Pages.

## Write a new piece

1. Copy `content/posts/_template.md` to `content/posts/YYYY-MM-DD-your-slug.md`.
2. Fill in the `title` at the top and write underneath. Plain text is fine;
   `**bold**`, `*italic*`, `> quotes` and `---` dividers all work.
   `draft: true` keeps it unpublished until you remove that line.
3. Preview locally (below), then commit and push. It's live in about a minute.

The address becomes `/writing/your-title/`.

## Edit everything else

| What | Where |
| --- | --- |
| Site name, tagline, contact links, ticker words | `data/site.yml` |
| Expertise (Work page) | `data/expertise.yml` |
| About text | `content/about.md` |
| Look and feel | `static/css/style.css` |
| Page layouts | `templates/` |

## Preview locally

```bash
pip install -r requirements.txt   # once
python build.py serve             # http://localhost:8000, rebuilds on save
python build.py serve --drafts    # include draft posts
```
