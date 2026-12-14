"""Build portable manuscript documents from the same ordered sections as text export."""
from datetime import datetime, timezone
from html import escape
from io import BytesIO
import posixpath
import re
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
EPUB_MIME = 'application/epub+zip'
WORD_NS = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
REL_NS = 'http://schemas.openxmlformats.org/package/2006/relationships'
OFFICE_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
XML = '<?xml version="1.0" encoding="UTF-8"?>'
INVALID_XML = re.compile(r'[\x00-\x08\x0B\x0C\x0E-\x1F\uD800-\uDFFF\uFFFE\uFFFF]')


def manuscript_import(raw, suffix):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            remaining = 24_000_000

            def read_xml(name):
                nonlocal remaining
                info = archive.getinfo(name)
                if not 0<info.file_size<=remaining:
                    raise ValueError('原稿解压后的正文超过 24 MB')
                remaining -= info.file_size
                with archive.open(info) as file:
                    content = file.read(info.file_size+1)
                if re.search(rb'<!\s*(?:ENTITY\b|DOCTYPE[^>]*\[)',content.replace(b'\0',b''),re.IGNORECASE):
                    raise ValueError('文件包含自定义 XML 实体或内嵌文档类型')
                return ET.fromstring(content)

            if suffix=='.docx':
                w = '{'+WORD_NS+'}'
                root = read_xml('word/document.xml')
                lines = []
                body = root.find(w+'body')
                for paragraph in body.iter(w+'p'):
                    style = paragraph.find(w+'pPr/'+w+'pStyle')
                    name = style.get(w+'val','').casefold() if style is not None else ''
                    if name=='byline':
                        continue
                    text = ''.join(node.text or '' if node.tag==w+'t' else '\t' if node.tag==w+'tab' else '\n' if node.tag==w+'br' else ''
                                   for node in paragraph.iter())
                    level = 0 if name=='title' else 1 if name in ('heading1','1') else 2 if name in ('heading2','2') else None
                    lines.append((level,text))
                return document_layout(lines)

            container = read_xml('META-INF/container.xml')
            entry = container.find('.//{*}rootfile')
            package_file = entry.attrib['full-path']
            package = read_xml(package_file)
            title = package.find('.//{*}metadata/{*}title')
            lines = [(0,title.text.strip()[:120])] if title is not None and title.text else []
            entries = {item.attrib['id']:item for item in package.findall('./{*}manifest/{*}item')}
            spine = package.findall('./{*}spine/{*}itemref')
            if len(spine)>2500:
                raise ValueError('EPUB 的正文文件数超过 2500')
            book_title = title.text.strip() if title is not None and title.text else ''
            section = 0
            for part in spine:
                item = entries[part.attrib['idref']]
                if part.get('linear')=='no' or 'nav' in item.get('properties','').split() or item.get('media-type')!='application/xhtml+xml':
                    continue
                href = urlsplit(item.attrib['href'])
                if href.scheme or href.netloc:
                    continue
                path = posixpath.normpath(posixpath.join(posixpath.dirname(package_file),unquote(href.path)))
                if path.startswith(('/','../')):
                    continue
                body = read_xml(path).find('./{*}body')
                if body is not None:
                    content = list(epub_text_lines(body))
                    if not any(text.strip() for level,text in content if level is None):
                        continue
                    section += 1
                    if section==1 and book_title and content and content[0]==(1,book_title):
                        content.pop(0)
                    if not any(level in (1,2) and text.strip() for level,text in content):
                        lines.append((1,f'第{section}节'))
                    lines.extend(content)
            return document_layout(lines)
    except (BadZipFile,ET.ParseError,KeyError,AttributeError,RuntimeError,NotImplementedError) as error:
        raise ValueError('无法读取原稿正文。请使用有效的 DOCX 或无加密 EPUB 文件') from error


def document_layout(lines):
    parent_is_chapter = False
    for index,(level,text) in enumerate(lines):
        if level==0:
            yield 'title',text
        elif level in (1,2) and text.strip():
            following = next((lines[i][0] for i in range(index+1,len(lines)) if lines[i][1].strip()),None) if level==1 else None
            volume = re.match(r'^(第\s*[0-9一二两三四五六七八九十百千万零〇]+\s*卷|volume\b|book\s+\w+)',text,re.I)
            chapter = re.match(r'^(第\s*[0-9一二两三四五六七八九十百千万零〇]+\s*[章节]|chapter\b)',text,re.I)
            if volume or (level==1 and following==2 and not chapter):
                parent_is_chapter = False
                yield 'volume',text
            elif level==2 and parent_is_chapter and not chapter:
                yield 'body',text
            else:
                if level==1:
                    parent_is_chapter = True
                yield 'chapter',text
        else:
            yield 'body',text


EPUB_OMIT = {'script','style','nav','aside','svg','img'}


def epub_text_lines(body):
    if body.text and body.text.strip():
        yield None,body.text.strip()
    for node in body:
        tag = node.tag.rsplit('}',1)[-1]
        if tag in ('p','h1','h2','h3','h4','h5','h6','li','blockquote','pre'):
            text = epub_inline_text(node).strip()
            yield {'h1':1,'h2':2}.get(tag),text
        elif tag not in EPUB_OMIT:
            yield from epub_text_lines(node)
        if node.tail and node.tail.strip():
            yield None,node.tail.strip()


def epub_inline_text(node):
    result = [node.text or '']
    for child in node:
        tag = child.tag.rsplit('}',1)[-1]
        if tag not in EPUB_OMIT:
            result.append('\n' if tag=='br' else epub_inline_text(child))
        result.append(child.tail or '')
    return ''.join(result)


def xml(value):
    return escape(INVALID_XML.sub('�', value), quote=True)


def docx_paragraph(value, style=None):
    properties = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ''
    segments = [f'<w:t xml:space="preserve">{xml(part)}</w:t>' for part in value.split('\t')]
    cjk = '<w:rPr><w:rFonts w:eastAsia="Songti SC" w:hint="eastAsia"/><w:lang w:eastAsia="zh-CN"/></w:rPr>'
    return '<w:p>'+properties+'<w:r>'+cjk+'<w:tab/>'.join(segments)+'</w:r></w:p>'


def manuscript_docx(title, parts, author=''):
    contents = [docx_paragraph(title,'Title')]
    if author:
        contents.append(docx_paragraph(author,'Byline'))
    for part in parts:
        if part['volume']:
            contents.append(docx_paragraph(part['volume'],'Heading1'))
        if part['title']:
            contents.append(docx_paragraph(part['title'],'Heading2' if part['grouped'] else 'Heading1'))
        contents.extend(docx_paragraph(line) for line in part['body'].splitlines())
    section = ('<w:sectPr><w:pgSz w:w="11907" w:h="16839"/>'
               '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
    document = f'{XML}<w:document xmlns:w="{WORD_NS}"><w:body>{"".join(contents)}{section}</w:body></w:document>'
    styles = f'''{XML}<w:styles xmlns:w="{WORD_NS}">
    <w:docDefaults><w:rPrDefault><w:rPr>
      <w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Songti SC"/>
      <w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="zh-CN" w:eastAsia="zh-CN"/>
    </w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="280" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
    <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
    <w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="38"/></w:rPr></w:style>
    <w:style w:type="paragraph" w:styleId="Byline"><w:name w:val="Byline"/><w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:spacing w:after="240"/></w:pPr></w:style>
    <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:keepLines/><w:spacing w:before="260" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
      <w:rPr><w:b/><w:sz w:val="30"/></w:rPr></w:style>
    <w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:keepLines/><w:spacing w:before="220" w:after="120"/><w:outlineLvl w:val="1"/></w:pPr>
      <w:rPr><w:b/><w:sz w:val="28"/></w:rPr></w:style></w:styles>'''
    data = BytesIO()
    with ZipFile(data,'w',ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml',f'''{XML}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Default Extension="xml" ContentType="application/xml"/>
            <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
            <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
            </Types>''')
        archive.writestr('_rels/.rels',f'{XML}<Relationships xmlns="{REL_NS}"><Relationship Id="rId1" Type="{OFFICE_REL}/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/_rels/document.xml.rels',f'{XML}<Relationships xmlns="{REL_NS}"><Relationship Id="rId1" Type="{OFFICE_REL}/styles" Target="styles.xml"/></Relationships>')
        archive.writestr('word/document.xml',document)
        archive.writestr('word/styles.xml',styles)
    return data.getvalue()


def xhtml(title, body):
    return (f'{XML}<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN" lang="zh-CN">'
            f'<head><title>{xml(title)}</title><link rel="stylesheet" href="style.css"/></head><body>{body}</body></html>')


def manuscript_epub(title, parts, author='', cover=None):
    book_id = f'urn:uuid:{uuid4()}'
    modified = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    toc, manifest, spine = [], [], []
    data = BytesIO()
    with ZipFile(data,'w',ZIP_DEFLATED) as archive:
        archive.writestr('mimetype',EPUB_MIME,compress_type=ZIP_STORED)
        archive.writestr('META-INF/container.xml',f'''{XML}<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
            <rootfiles><rootfile full-path="EPUB/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>''')
        archive.writestr('EPUB/style.css','body{line-height:1.55} h1,h2{line-height:1.3} p{margin:0 0 .65em} .prose p{white-space:pre-wrap} img{max-width:100%;height:auto}')
        if cover:
            archive.writestr('EPUB/cover.png',cover)
            archive.writestr('EPUB/cover.xhtml',xhtml(title,f'<section epub:type="cover"><img src="cover.png" alt="{xml(title)}"/></section>'))
            manifest.extend(['<item id="cover-image" href="cover.png" media-type="image/png" properties="cover-image"/>',
                             '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>'])
            spine.append('<itemref idref="cover"/>')
            toc.append('<li><a href="cover.xhtml">封面</a></li>')
        for index, part in enumerate(parts,1):
            ident = f'part{index}'
            filename = ident+'.xhtml'
            label = part['title'] or (title if len(parts)==1 else f'第 {index} 节')
            heading = f'<h1>{xml(part["volume"])}</h1>' if part['volume'] else ''
            if part['title']:
                level = 'h2' if part['grouped'] else 'h1'
                heading += f'<{level}>{xml(part["title"])}</{level}>'
            elif index==1:
                heading += f'<h1>{xml(title)}</h1>'
            paragraphs = ''.join('<p>'+xml(line)+'</p>' if line.strip() else '<p><br/></p>' for line in part['body'].splitlines())
            archive.writestr('EPUB/'+filename,xhtml(label,heading+'<div class="prose">'+paragraphs+'</div>'))
            manifest.append(f'<item id="{ident}" href="{filename}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="{ident}"/>')
            toc_label = part['volume']+' / '+label if part['volume'] else label
            toc.append(f'<li><a href="{filename}">{xml(toc_label)}</a></li>')
        archive.writestr('EPUB/nav.xhtml',xhtml('目录','<nav epub:type="toc" id="toc"><h1>目录</h1><ol>'+''.join(toc)+'</ol></nav>'))
        creator = f'<dc:creator>{xml(author)}</dc:creator>' if author else ''
        archive.writestr('EPUB/book.opf',f'''{XML}<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">
            <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="book-id">{book_id}</dc:identifier>
            <dc:title>{xml(title)}</dc:title><dc:language>zh-CN</dc:language>{creator}
            <meta property="dcterms:modified">{modified}</meta></metadata>
            <manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
            <item id="css" href="style.css" media-type="text/css"/>{''.join(manifest)}</manifest>
            <spine>{''.join(spine)}</spine></package>''')
    return data.getvalue()
