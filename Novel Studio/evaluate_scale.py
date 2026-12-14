"""Repeatable storage and continuity checks using synthetic manuscripts."""
import argparse
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

import studio


SIZES = (30_000, 100_000, 300_000, 1_000_000, 3_000_000)
ANCHOR = '阿棠把紫藤铜钥藏在西栈桥第三块木板下。'
SECRET = '黑檀匣里保存着潮印。'
PARAGRAPH = '清晨河雾渐散，船工沿着石堤报潮。等渡船靠稳，行李才一件件送上岸。'


def timed_p95(action, repeats=20):
    durations = []
    for _ in range(repeats):
        start = perf_counter()
        action()
        durations.append((perf_counter() - start)*1000)
    return sorted(durations)[math.ceil(repeats*.95)-1]


def seed_book(characters, *, include_next=True):
    pid = studio.create_project({'title':'潮汐试卷','idea':'一把钥匙连接前后两卷。'})
    count = math.ceil(characters/3000)
    with studio.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        now = studio.timestamp()
        c.executemany('INSERT INTO volumes VALUES(?,?,?,?)',[(pid,1,'第一卷 · 启潮',''),(pid,count//2+1,'第二卷 · 归潮','')])
        anchored_version = None
        for number in range(1,count+1):
            prefix = ANCHOR+'\n'+SECRET+'\n' if number==3 else f'渡口第{number}天。\n'
            length = min(3000,characters-(number-1)*3000)
            body = (prefix+PARAGRAPH*math.ceil(length/len(PARAGRAPH)))[:length]
            title = f'第{number}章 渡口来信'
            chapter_id = c.execute('INSERT INTO chapters(project_id,number,title,body,updated) VALUES(?,?,?,?,?)',
                                   (pid,number,title,body,now)).lastrowid
            facts = [{'category':'事件','fact':f'渡口第{number}天照常通船','evidence':prefix.splitlines()[0]}]
            if number==3:
                facts = [{'category':'伏笔','fact':'紫藤铜钥藏在西栈桥','evidence':ANCHOR},
                         {'category':'事件','fact':SECRET,'evidence':SECRET}]
            report = {'summary':'合成语料','issues':[],'memory':facts}
            review_id = studio.insert_chapter_artifact(c,pid,chapter_id,'review',1,'fixture',report,'fixture')
            version = c.execute('''INSERT INTO versions(chapter_id,number,source_revision,title,body,memory,review_id,context_key,created)
                VALUES(?,1,1,?,?,?,?,?,?)''',(chapter_id,title,body,studio.pack(facts),review_id,'fixture',now)).lastrowid
            c.execute('UPDATE chapters SET current_version=? WHERE id=?',(version,chapter_id))
            if number==3:
                anchored_version = version
    secret_id = studio.save_secret({'project_id':pid,'title':'匣中物','truth':SECRET,'markers':'潮印'})
    studio.save_memory_restriction({'project_id':pid,'version':anchored_version,'position':1,'secret_id':secret_id})
    studio.save_asset({'project_id':pid,'kind':'伏笔','state':'已埋设','title':'紫藤铜钥',
        'detail':'西栈桥的铜钥匙。','source_version':anchored_version,'evidence':ANCHOR})
    if not include_next:
        return pid,count,None
    target = studio.create_chapter({'project_id':pid})
    with studio.connect() as c:
        h = studio.chapter(c,target)
        studio.save_chapter(c,{**h,'brief':'回收第 3 章的紫藤铜钥。'})
    return pid,count,target


def check_scale(characters):
    with TemporaryDirectory() as directory:
        studio.DB = Path(directory)/'evaluation.sqlite'
        studio.init()
        pid,count,target = seed_book(characters)
        with studio.connect() as c:
            assert c.execute('PRAGMA quick_check').fetchone()[0]=='ok'
            assert c.execute('SELECT sum(length(body)) FROM chapters WHERE project_id=?',(pid,)).fetchone()[0]==characters
            book = studio.workbench(c,pid,target)
            assert len(book['chapters'])==count+1 and len(book['volumes'])==2 and not book['readiness']['error']
            context = book['readiness']['context']
            assert any(item['章节']==3 and ANCHOR in item['原文'] for item in context['章纲指定的必读原文'])
            assert '潮印' not in studio.pack(context)
            assert studio.project_memory(c,pid,'紫藤铜钥')[0]['evidence']==ANCHOR
            former = book['chapters'][2]['id']
            directory_ms = timed_p95(lambda:studio.project_list(c))
            chapter_ms = timed_p95(lambda:studio.workbench(c,pid,target))
            h = studio.chapter(c,former)
            revised = studio.save_chapter(c,{**h,'body':'阿棠把钥匙交给了船工。'})
            key,_ = studio.source_context(c,studio.project(c,pid),revised)
            review = studio.insert_chapter_artifact(c,pid,former,'review',revised['revision'],key,
                                                   {'summary':'合成变更','issues':[],'memory':[]},'fixture')
        studio.finalize({**revised,'review_id':review})
        with studio.connect() as c:
            assert any(item['id']==target for item in studio.chapter_impact(c,pid,former)['chapters'])
            assert studio.workbench(c,pid,target)['readiness']['error']
        return count,directory_ms,chapter_ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--local-model',help='Also review 30,000 characters with this installed Ollama model')
    parser.add_argument('--semantic',action='store_true',help='Run actual Ollama vector recall on 300,000 characters')
    args = parser.parse_args()
    print('| 正式稿字符数 | 正式章节 | 目录查询 P95 (ms) | 打开续写章与上下文 P95 (ms) |')
    print('| ---: | ---: | ---: | ---: |')
    for characters in SIZES:
        chapters,directory,context = check_scale(characters)
        print(f'| {characters:,} | {chapters:,} | {directory:.1f} | {context:.1f} |',flush=True)
    if args.semantic:
        with TemporaryDirectory() as directory:
            studio.DB = Path(directory)/'semantic.sqlite'
            studio.init()
            pid,count,target = seed_book(300_000)
            index = studio.build_memory_index({'project_id':pid})
            with studio.connect() as c:
                h = studio.chapter(c,target)
                protected = studio.chapter_visibility(c,studio.project(c,pid),h,for_context=True)[2]
                query = '以前用来打开旧锁的工具藏在西边的木栈道下面'
                assert studio.project_memory(c,pid,query)==[]
                matches,note = studio.semantic_facts(c,pid,query,before=h['number'],protected=protected)
                assert any(match['chapter']==3 and match['evidence']==ANCHOR for match in matches),note
                assert all('潮印' not in match['evidence'] for match in matches)
            print(f'\n{studio.MEMORY_MODEL} 建立 {index["indexed"]} 条事实索引，第 {count+1} 章用改述找到第 3 章引文。',flush=True)
    if args.local_model:
        with TemporaryDirectory() as directory:
            studio.DB = Path(directory)/'local-model.sqlite'
            studio.init()
            pid,count,_ = seed_book(30_000,include_next=False)
            studio.save_model_settings({'provider':'ollama','local_model':args.local_model})
            job_id = studio.queue_task({'kind':'manuscript','request_id':'scale-local','input':{'project_id':pid}})
            deadline = perf_counter()+900
            while perf_counter()<deadline:
                with studio.connect() as c:
                    status = studio.task_public(c,job_id,True)
                    if status['status']=='done':
                        report = studio.workbench(c,pid)['manuscript_review']['report']['payload']
                        assert report['parts']==count
                        print(f'\n{args.local_model} 完成 {count} 章整篇审稿，记录 {status["steps"]} 步，服务报告 {status["tokens"] or 0} Tokens。')
                        break
                    if status['status'] in ('paused','failed','cancelled','interrupted'):
                        raise RuntimeError(status['error'] or status['status'])
                sleep(1)
            else:
                raise RuntimeError('本机模型阅读超过 900 秒')


if __name__=='__main__':
    main()
