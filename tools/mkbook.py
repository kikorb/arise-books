"""Genera los ePubs del catálogo de arise-books a partir de texto.

Uso: python3 tools/mkbook.py <salida.epub> <titulo> <autor> <fuente:json>

El JSON de `fuente` describe de dónde sale el texto y cómo trocearlo en
capítulos. Cada capítulo acaba en (etiqueta, [párrafos]).
"""

import json
import re
import sys
import time
import zipfile
import urllib.request
import urllib.parse
from html.parser import HTMLParser

UA = {"User-Agent": "Arise/0.1 (kikorb@gmail.com)"}
WS_API = "https://es.wikisource.org/w/api.php?"

SKIP_CLASS = ("ws-noexport", "wsbox", "nav", "mw-editsection", "catlinks", "printfooter",
              "mw-indicators", "prp-pages-index", "ws-header", "noprint", "metadata")
BLOCK = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "blockquote",
         "section", "article"}


def ws_get(params, tries=4):
    url = WS_API + urllib.parse.urlencode(params)
    for attempt in range(tries):
        try:
            return json.load(urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=60))
        except Exception:
            time.sleep(3 + attempt * 3)
    return {}


def archive_text(identifier):
    meta = json.load(urllib.request.urlopen(
        urllib.request.Request("https://archive.org/metadata/" + identifier, headers=UA),
        timeout=60))
    names = [f["name"] for f in meta["files"] if f.get("name", "").endswith("_djvu.txt")]
    if not names:
        return None
    url = "https://archive.org/download/%s/%s" % (identifier, urllib.parse.quote(names[0]))
    return urllib.request.urlopen(
        urllib.request.Request(url, headers=UA), timeout=120).read().decode("utf8", "replace")


def _blocks(text):
    out = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [re.sub(r"\s+", " ", line).strip() for line in chunk.split("\n")]
        lines = [line for line in lines if line]
        if not lines:
            continue
        joined = lines[0]
        for line in lines[1:]:
            joined += ("" if joined.endswith(("-", "\u2011")) else " ") + line
        joined = re.sub(r"\s+", " ", joined).strip()
        if joined:
            out.append(joined)
    return out


def html_paragraphs(markup):
    class Extractor(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.buffer = []
            self.stack = []

        @property
        def hidden(self):
            return any(self.stack)

        def handle_starttag(self, tag, attrs):
            classes = " ".join(value for key, value in attrs if key == "class" and value)
            hide = any(s in classes for s in SKIP_CLASS) or tag in ("style", "script")
            self.stack.append(hide or (self.stack[-1] if self.stack else False))
            if hide:
                return
            if tag in BLOCK:
                self.buffer.append("\n\n")
            if tag == "br":
                self.buffer.append("\n")

        def handle_endtag(self, tag):
            if self.stack:
                self.stack.pop()
            if tag in BLOCK and not self.hidden:
                self.buffer.append("\n\n")

        def handle_data(self, data):
            if not self.hidden:
                self.buffer.append(data)

    parser = Extractor()
    parser.feed(markup)
    parser.close()
    return _blocks("".join(parser.buffer))


def _esc(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _slug(title):
    return re.sub(r"\W+", "-", title.lower()).strip("-") or "libro"


def build(path, title, author, chapters, language="es"):
    ids = ["c%03d" % i for i in range(len(chapters))]
    uid = "urn:arise:" + _slug(title)

    opf = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" xml:lang="%s">' % language,
           '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">',
           '    <dc:identifier id="arise">%s</dc:identifier>' % uid,
           '    <dc:title>%s</dc:title>' % _esc(title),
           '    <dc:creator>%s</dc:creator>' % _esc(author),
           '    <dc:language>%s</dc:language>' % language,
           '    <meta property="dcterms:modified">2026-12-29T00:00:00Z</meta>',
           '  </metadata>',
           '  <manifest>',
           '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
           '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>']
    opf += ['    <item id="%s" href="text/%s.xhtml" media-type="application/xhtml+xml"/>' % (cid, cid)
            for cid, _ in zip(ids, chapters)]
    opf += ['  </manifest>', '  <spine toc="ncx">']
    opf += ['    <itemref idref="%s"/>' % cid for cid in ids]
    opf += ['  </spine>', '</package>']

    nav = ['<?xml version="1.0" encoding="UTF-8"?>', '<!DOCTYPE html>',
           '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="%s">' % language,
           '<head><meta charset="utf-8"/><title>%s</title></head>' % _esc(title),
           '<body><nav epub:type="toc" id="toc"><ol>']
    nav += ['<li><a href="text/%s.xhtml">%s</a></li>' % (cid, _esc(label))
            for cid, (label, _) in zip(ids, chapters)]
    nav += ['</ol></nav></body></html>']

    ncx = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">',
           '  <head><meta name="dtb:uid" content="%s"/></head>' % uid,
           '  <docTitle><text>%s</text></docTitle>' % _esc(title),
           '  <navMap>']
    for order, (cid, (label, _)) in enumerate(zip(ids, chapters), start=1):
        ncx += ['    <navPoint id="np%d" playOrder="%d">' % (order, order),
                '      <navLabel><text>%s</text></navLabel>' % _esc(label),
                '      <content src="text/%s.xhtml"/>' % cid,
                '    </navPoint>']
    ncx += ['  </navMap>', '</ncx>']

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip",
                         compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml",
                         '<?xml version="1.0" encoding="UTF-8"?>'
                         '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                         '<rootfiles><rootfile full-path="OEBPS/content.opf" '
                         'media-type="application/oebps-package+xml"/></rootfiles></container>')
        archive.writestr("OEBPS/content.opf", "\n".join(opf))
        archive.writestr("OEBPS/nav.xhtml", "\n".join(nav))
        archive.writestr("OEBPS/toc.ncx", "\n".join(ncx))
        for cid, (label, paragraphs) in zip(ids, chapters):
            body = "\n".join("<p>%s</p>" % _esc(p) for p in paragraphs)
            archive.writestr("OEBPS/text/%s.xhtml" % cid,
                             '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
                             '<html xmlns="http://www.w3.org/1999/xhtml" lang="%s"><head>'
                             '<meta charset="utf-8"/><title>%s</title></head>'
                             '<body><h1>%s</h1>%s</body></html>'
                             % (language, _esc(label), _esc(label), body))
    return len(chapters)
