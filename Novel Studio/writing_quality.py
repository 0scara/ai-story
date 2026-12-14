"""Local quality checks for manuscript candidates and formal chapters."""
import re
import unicodedata
from difflib import SequenceMatcher
from hashlib import sha256


MIN_CHAPTER = 200


def normalized_body(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFC', text))


def chapter_duplicate(c, chapter, body):
    normalized = normalized_body(body)
    if len(normalized)<MIN_CHAPTER:
        return None
    siblings = c.execute('''SELECT h.number,h.title,h.body,v.body AS formal FROM chapters h
        LEFT JOIN versions v ON v.id=h.current_version WHERE h.project_id=? AND h.id<>?
        ORDER BY abs(h.number-?),h.number''',(chapter['project_id'],chapter['id'],chapter['number']))
    for row in siblings:
        for edition in ('formal','body'):
            if row[edition] and normalized_body(row[edition])==normalized:
                return {'chapter':row['number'],'title':row['title'],'edition':'正式稿' if edition=='formal' else '草稿'}
    return None


def duplicate_message(match):
    return f'本章正文与第 {match["chapter"]} 章「{match["title"]}」的{match["edition"]}一致。'


def project_duplicates(c, pid):
    first_by_body, duplicates = {}, []
    rows = c.execute('''SELECT h.number,h.title,h.body,v.body AS formal
        FROM chapters h LEFT JOIN versions v ON v.id=h.current_version
        WHERE h.project_id=? ORDER BY h.number''',(pid,))
    for row in rows:
        seen = set()
        for text,edition in ((row['formal'],'正式稿'),(row['body'],'草稿')):
            text = normalized_body(text or '')
            if len(text)<MIN_CHAPTER or text in seen:
                continue
            seen.add(text)
            location = {'number':row['number'],'title':row['title'],'edition':edition}
            earlier = first_by_body.setdefault(sha256(text.encode()).digest(),location)
            if earlier is not location:
                duplicates.append({'first':earlier,'second':location,'characters':len(text)})
    return duplicates


def repeated_seam(text, before='', after=''):
    """Find a substantial exact overlap across the boundary of a local edit."""
    for left,right in ((before[-220:],text[:220]),(text[-220:],after[:220])):
        if left and right:
            left_text = ''.join(char for char in left if not char.isspace())
            positions = [i for i,char in enumerate(right) if not char.isspace()]
            right_text = ''.join(right[i] for i in positions)
            match = SequenceMatcher(None,left_text,right_text,autojunk=False).find_longest_match()
            if match.size>=24:
                return right[positions[match.b]:positions[match.b+min(match.size,80)-1]+1]
    return ''


def repeated_passage(text):
    seen = set()
    for raw in re.split(r'[。！？!?\n]+',text):
        sentence = raw.strip().strip('“”‘’')
        normalized = normalized_body(sentence)
        if len(normalized)>=24:
            if normalized in seen:
                return sentence[:80]
            seen.add(normalized)
    return ''
