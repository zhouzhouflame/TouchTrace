"""Build the local Chinese documentation site from docs/zh/*.md."""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "zh"
SITE = ROOT / "docs" / "site"
DEST = SITE / "dist"
ESC = html.escape

LOGO = '<svg viewBox="0 0 32 32" aria-hidden="true"><rect x="3" y="3" width="26" height="26" rx="8" fill="currentColor"/><path d="M10 10h12M16 10v13M10 21l4 3" stroke="white" stroke-width="2.4" stroke-linecap="round" fill="none"/><circle cx="23" cy="22" r="2" fill="#99f6e4"/></svg>'
SEARCH = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4.5 4.5"/></svg>'


def render_markdown(source: str):
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    tokens = md.parse(source)
    title = tokens[1].content
    headings = []
    section = 0
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag in {"h2", "h3"}:
            section += 1
            ident = f"section-{section}"
            token.attrSet("id", ident)
            headings.append((ident, tokens[index + 1].content, token.tag))
        for child in token.children or []:
            if child.type == "link_open":
                href = child.attrGet("href") or ""
                parts = urlsplit(href)
                if not parts.scheme and parts.path.endswith(".md"):
                    child.attrSet("href", href.replace(".md", ".html", 1))

    def fence(items, idx, options, env):
        token = items[idx]
        language = token.info.strip() or "text"
        return ('<div class="code-block"><div class="code-top"><span>'
                + ESC(language) + '</span><button class="copy-code" type="button" aria-label="复制代码">复制</button>'
                + '</div><pre><code>' + ESC(token.content) + '</code></pre></div>')

    md.renderer.rules["fence"] = fence
    md.renderer.rules["table_open"] = lambda *args: '<div class="table-scroll" tabindex="0"><table>'
    md.renderer.rules["table_close"] = lambda *args: '</table></div>'
    body = md.renderer.render(tokens[3:], md.options, {})
    return title, headings, body


def main():
    groups = json.loads((SITE / "navigation.json").read_text(encoding="utf-8"))
    pages = {}
    for group in groups:
        for slug in group["pages"]:
            source = (SOURCE / f"{slug}.md").read_text(encoding="utf-8")
            title, headings, body = render_markdown(source)
            pages[slug] = dict(slug=slug, title=title, headings=headings, body=body,
                               source=source, group=group["label"])
    DEST.mkdir(parents=True, exist_ok=True)
    (DEST / "assets").mkdir(exist_ok=True)
    (DEST / "sources").mkdir(exist_ok=True)
    if (SOURCE / "downloads").is_dir():
        shutil.copytree(SOURCE / "downloads", DEST / "downloads", dirs_exist_ok=True)
    for name in ("docs.css", "docs.js"):
        shutil.copy2(SITE / "assets" / name, DEST / "assets" / name)
    search_index = [dict(title=p["title"], group=p["group"], url=f"{s}.html",
                         text=re.sub(r"[#`*|]", "", p["source"])) for s, p in pages.items()]
    (DEST / "assets" / "search-index.js").write_text(
        "window.DOCS_INDEX = " + json.dumps(search_index, ensure_ascii=False) + ";\n", encoding="utf-8")
    order = list(pages)
    for slug, page in pages.items():
        nav = []
        for group in groups:
            links = []
            for key in group["pages"]:
                current = ' aria-current="page"' if key == slug else ''
                links.append(f'<a href="{key}.html"{current}>{ESC(pages[key]["title"])}</a>')
            nav.append(f'<section class="nav-group"><h2>{ESC(group["label"])}</h2>{"".join(links)}</section>')
        toc = ''.join(f'<a href="#{ident}" class="{level}">{ESC(text)}</a>' for ident, text, level in page["headings"])
        position = order.index(slug)
        pager = []
        for offset, label, arrow in [(-1, "上一页", "←"), (1, "下一页", "→")]:
            target = position + offset
            if 0 <= target < len(order):
                other = pages[order[target]]
                pager.append(f'<a class="{"next" if offset == 1 else "previous"}" href="{other["slug"]}.html"><span>{label} {arrow}</span><strong>{ESC(other["title"])}</strong></a>')
            else:
                pager.append('<span></span>')
        text_json = json.dumps(page["source"], ensure_ascii=False).replace("<", "\\u003c")
        description = next((line for line in page["source"].splitlines()[1:] if line.strip()), "TouchTrace 中文文档")
        document = f'''<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="{ESC(description, quote=True)}">
<title>{ESC(page['title'])} | TouchTrace 文档</title>
<script>try{{document.documentElement.dataset.theme=localStorage.getItem('touchtrace-docs-theme')||'light'}}catch(e){{}}</script>
<link rel="stylesheet" href="assets/docs.css">
<script src="assets/search-index.js" defer></script><script src="assets/docs.js" defer></script></head>
<body><a class="skip-link" href="#main">跳转到内容</a>
<header class="header"><a class="brand" href="index.html">{LOGO}<span>TouchTrace <small>文档</small></span></a>
<button class="search-trigger" id="open-search" type="button">{SEARCH}<span>搜索文档</span><kbd>Ctrl K</kbd></button>
<div class="header-actions"><span class="language">简体中文</span><button id="theme-toggle" class="icon-button" type="button" aria-label="切换深色模式" title="切换主题">◐</button><button id="menu-toggle" class="icon-button" type="button" aria-label="打开章节导航" aria-controls="sidebar" aria-expanded="false">☰</button></div></header>
<div class="nav-shade" id="nav-shade"></div>
<aside class="sidebar" id="sidebar" aria-label="章节导航"><nav>{''.join(nav)}</nav><div class="sidebar-foot"><span class="status-dot"></span> TouchTrace <span>0.1.0</span></div></aside>
<div class="page"><main id="main" tabindex="-1"><div class="breadcrumb"><a href="index.html">文档</a><span>/</span>{ESC(page['group'])}</div>
<div class="page-title"><p class="eyebrow">{ESC(page['group'])}</p><h1>{ESC(page['title'])}</h1><button type="button" id="copy-page" class="copy-page">复制页面</button></div>
<details class="mobile-toc"><summary>本页内容</summary><nav>{toc}</nav></details>
<article class="prose">{page['body']}</article>
<div class="article-meta"><a href="sources/{slug}.md" download="{slug}.md">下载本页 Markdown <span aria-hidden="true">↗</span></a><a href="#main">回到顶部 ↑</a></div>
<nav class="pager" aria-label="上一篇与下一篇">{''.join(pager)}</nav>
<footer>TouchTrace <span>·</span> 真实手机使用行为模拟与 Benchmark 构建</footer></main>
<aside class="toc" aria-label="本页目录"><p>本页内容</p><nav><a href="#main" class="active">概述</a>{toc}</nav></aside></div>
<dialog id="search-dialog" aria-labelledby="search-title"><form method="dialog" class="search-head"><label for="search-input" id="search-title">{SEARCH}<span class="sr-only">搜索中文文档</span></label><input id="search-input" type="search" placeholder="搜索命令、工具或使用步骤…" autocomplete="off"><button value="cancel" aria-label="关闭搜索">Esc</button></form><div id="search-results" aria-live="polite"></div><div class="search-foot">输入关键词查找文档 <span>Esc 关闭</span></div></dialog>
<div id="toast" class="toast" role="status" aria-live="polite"></div><script type="application/json" id="page-markdown">{text_json}</script>
</body></html>'''
        (DEST / f"{slug}.html").write_text(document, encoding="utf-8")
        (DEST / "sources" / f"{slug}.md").write_text(page["source"], encoding="utf-8")
    # A dotfile enables static publishing on hosts that otherwise process Markdown.
    (DEST / ".nojekyll").touch()
    print(f"Built {len(pages)} Chinese pages: {DEST / 'index.html'}")


if __name__ == "__main__":
    main()
