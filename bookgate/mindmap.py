"""为同一份阅读结果生成离线导图。浏览器按实际文字尺寸排版。"""
from html import escape

from .reading import FIELDS


def _branch(topic, chapter):
    leaves = [f'<li><b>{label}</b>{escape(topic[key])}</li>' for key, label in FIELDS.items()]
    if chapter:
        links = [f'<a href="#part-{chapter}-{n}">块 {n}</a>' for n in topic["sources"]]
    else:
        links = [f'<a href="#map-{n}">第 {n} 章</a>' for n in topic["sources"]]
    leaves.append('<li><b>来源范围</b>' + " ".join(links) + '</li>')
    return (f'<li><details><summary>{escape(topic["title"])}</summary>'
            f'<ul>{"".join(leaves)}</ul></details></li>')


def _section(section, number, label):
    branches = "".join(_branch(topic, number) for topic in section["topics"])
    parts = "".join(
        f'<article id="part-{number}-{i}"><b>块 {i}</b> {escape(part["summary"])}'
        f'<blockquote>{escape(part["quote"])}</blockquote>'
        f'<a href="#map-{number}">返回本章导图</a></article>'
        for i, part in enumerate(section.get("parts", []), 1))
    return (f'<section id="map-{number}"><p>{escape(section["summary"])}</p>'
            f'<div class="viewport" tabindex="0" aria-label="可滚动导图">'
            f'<div class="tree"><h2>{escape(label)}</h2><ul>{branches}</ul></div></div>'
            f'{parts}</section>')


def render(book):
    options, sections = [], []
    for i, section in enumerate([book, *book["chapters"]]):
        label = (f"第 {i} 章 · " if i else "全书 · ") + section["title"]
        options.append(f'<option value="map-{i}">{escape(label)}</option>')
        sections.append(_section(section, i, label))
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(book["title"])} · 思维导图</title><style>{STYLE}</style>'
            '<body><nav><a href="#map-0">全书</a>'
            f'<select aria-label="切换导图">{"".join(options)}</select>'
            '<button id="expand">展开全部</button><button id="collapse">收起全部</button>'
            '<label>缩放 <input type="range" min="50" max="180" value="100"></label></nav>'
            f'<main>{"".join(sections)}</main><script>{SCRIPT}</script></body></html>')


STYLE = """
body {margin:0; font:16px/1.6 system-ui,sans-serif; color:#18334a; background:#f7fafc}
nav {display:flex; gap:.6rem; flex-wrap:wrap; align-items:center; padding:.75rem;
     position:sticky; top:0; z-index:1; background:white; border-bottom:1px solid #ccdbe5}
select,button {font:inherit; max-width:42vw; padding:.3em; cursor:pointer}
a {color:#17649b}
p,article {max-width:55rem; margin:1rem auto; padding:0 1rem; overflow-wrap:anywhere}
article {scroll-margin-top:10rem; padding:1rem}
article:target {background:#fff3c9}
blockquote {white-space:pre-wrap; margin:.6em 0; border-left:3px solid #76adab; padding-left:1em}
.viewport {overflow:auto; max-height:72vh; background:white}
.tree {display:flex; align-items:center; width:max-content; margin:auto; padding:1.2em;
       overflow-wrap:anywhere; --line:2px solid #89acbd}
h2,summary,li li {border-radius:.5em; padding:.65em 1em; margin:0; box-sizing:border-box}
h2 {width:10em; background:#18334a; color:white; font-size:1.1em}
summary {width:13em; cursor:pointer; background:#d9f1ed; color:#144f48; font-weight:600}
details[open] {display:grid; grid-template-columns:auto auto; align-items:center}
ul {list-style:none; margin:0; padding:0 0 0 2em; position:relative}
li {position:relative; margin:.6em 0}
li li {width:24em; background:#f2f6fa}
b {display:block; color:#12645b}
ul:before,li:before,li:after {content:""; position:absolute; top:50%; width:1em}
ul:before {left:0; border-top:var(--line)}
@media(min-width:601px) {
    h2 {position:sticky; top:.75em; bottom:.75em}
    h2:after {content:""; position:absolute; top:50%; left:100%; width:1rem; border-top:var(--line)}
    .tree>ul:before {display:none}
}
li:before {left:-1em; border-top:var(--line)}
li:after {left:-1em; border-left:var(--line); top:-.31em; bottom:-.31em; width:0}
li:first-child:after {top:50%}
li:last-child:after {bottom:50%}
@media(max-width:600px) {
    .tree {flex-direction:column; align-items:start}
    .tree>ul {padding-top:.5em}
    .tree>ul:before {top:0; left:1em; height:2.5em; width:0; border-left:var(--line)}
    details[open] {display:block}
    li li {width:15em}
}
"""

SCRIPT = """
const picker = document.querySelector('select');
const maps = Array.from(document.querySelectorAll('section'));
function navigate() {
    const target = document.getElementById(location.hash.slice(1));
    const current = target?.closest('section') || maps[0];
    for (const map of maps) map.hidden = map !== current;
    picker.value = current.id;
    if (target?.matches('article')) target.scrollIntoView();
    else window.scrollTo(0, 0);
}
picker.onchange = () => { location.hash = picker.value; };
window.addEventListener('hashchange', navigate);
function fold(open) {
    for (const node of document.querySelectorAll('section:not([hidden]) details')) {
        node.open = open;
    }
}
document.getElementById('expand').onclick = () => fold(true);
document.getElementById('collapse').onclick = () => fold(false);
document.querySelector('input').oninput = event => {
    document.querySelector('main').style.fontSize = event.target.value + '%';
};
navigate();
"""
