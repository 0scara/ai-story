"""EPUB assembly and package exports from approved chapter and metadata versions."""
import hashlib
import json
import re
from html import escape
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from .covers import filename
from .db import Problem, many, now, one

INVALID_XML = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def xml_check(*values):
    if any(INVALID_XML.search(value) for value in values):
        raise Problem(422,"正文或标题含电子文档无法保存的控制字符，可导出 TXT 或移除后重新定稿")


def finished_chapters(connection,project):
    info=one(connection,"""SELECT v.title,v.brief,v.revision FROM projects p JOIN project_versions v
        ON v.project_id=p.id AND v.revision=p.current_revision WHERE p.id=?""",(project,))
    chapters=many(connection,"""SELECT c.title,v.body,o.needs_review,o.commit_id FROM chapters c
        LEFT JOIN official_chapters o ON o.chapter_id=c.id LEFT JOIN formal_commits f ON f.id=o.commit_id
        LEFT JOIN versions v ON v.id=f.version_id WHERE c.project_id=? ORDER BY c.position""",(project,))
    if not chapters:
        raise Problem(409,"作品尚无章节")
    if any(row["body"] is None or row["needs_review"] for row in chapters):
        raise Problem(409,"请先完成全部章节定稿和下游复核")
    return info,chapters


def signature(info,chapters):
    fingerprint=json.dumps([info["revision"],[c["commit_id"] for c in chapters]],separators=(",",":"))
    return hashlib.sha256(fingerprint.encode()).hexdigest()


def epub(project,title,chapters,cover=None):
    xml_check(title,*(part for chapter in chapters for part in (chapter["title"],chapter["body"])))
    package_title=escape(title)
    manifest=['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>']
    spine=[]
    nav=[]
    stream=BytesIO()
    xmlns='xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN"'
    container='''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>'''
    with ZipFile(stream,"w",compression=ZIP_DEFLATED) as archive:
        archive.writestr("mimetype","application/epub+zip",compress_type=ZIP_STORED)
        archive.writestr("META-INF/container.xml",container)
        if cover:
            file=filename(cover)
            archive.writestr("EPUB/"+file,cover["data"])
            manifest.append(f'<item id="cover-image" href="{file}" media-type="{cover["media_type"]}" properties="cover-image"/>')
            manifest.append('<item id="cover-page" href="cover.xhtml" media-type="application/xhtml+xml"/>')
            spine.append('<itemref idref="cover-page"/>')
            archive.writestr("EPUB/cover.xhtml",
                             f'<html {xmlns}><head><title>封面</title></head><body><img src="{file}" alt="{package_title}" /></body></html>')
        for index,chapter in enumerate(chapters,1):
            heading=escape(chapter["title"])
            page=f"chapter-{index}.xhtml"
            key=f"c{index}"
            manifest.append(f'<item id="{key}" href="{page}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="{key}"/>')
            nav.append(f'<li><a href="{page}">{heading}</a></li>')
            body="".join("<p>"+escape(line)+"</p>" for line in chapter["body"].split("\n"))
            archive.writestr("EPUB/"+page,
                             f'<html {xmlns}><head><title>{heading}</title></head><body><h1>{heading}</h1>{body}</body></html>')
        archive.writestr("EPUB/nav.xhtml",f'''<html {xmlns} xmlns:epub="http://www.idpf.org/2007/ops"><head><title>目录</title></head>
<body><nav epub:type="toc" id="toc"><h1>目录</h1><ol>{"".join(nav)}</ol></nav></body></html>''')
        archive.writestr("EPUB/package.opf",f'''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id" xml:lang="zh-CN">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="book-id">urn:uuid:{project}</dc:identifier><dc:title>{package_title}</dc:title><dc:language>zh-CN</dc:language>
<meta property="dcterms:modified">{now().replace("+00:00","Z")}</meta>
</metadata><manifest>{"".join(manifest)}</manifest><spine>{"".join(spine)}</spine></package>''')
    return stream.getvalue()
