"""Run a labeled continuity benchmark through the local Novel Studio job queue."""
import argparse
import base64
import json
import re
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4

import studio
from evaluate_scale import ANCHOR, SECRET, seed_book


def queue_and_wait(kind, inputs):
    job_id = studio.queue_task({'kind':kind,'request_id':uuid4().hex,'input':inputs})
    deadline = perf_counter()+300
    while perf_counter()<deadline:
        with studio.connect() as c:
            job = studio.task_public(c,job_id,True)
            if job['status']=='done':
                usage = c.execute('SELECT count(*),coalesce(sum(tokens),0),count(tokens) FROM ai_usage WHERE job_id=?',
                                  (job_id,)).fetchone()
                return {**job,'usage':{'calls':usage[0],'tokens':usage[1],'measured_calls':usage[2]}}
            if job['status'] not in ('running','queued'):
                raise RuntimeError(f'{kind}: {job["status"]}: {job["error"]}')
        sleep(.15)
    raise RuntimeError(f'{kind} did not finish in 300 seconds')


def valid_span(quote, text):
    return isinstance(quote,str) and len(quote.strip())>=4 and quote in text


def extract_cases(cases):
    body = ''.join(f'第 {number} 章 样稿 {number}\n{case["body"]}\n' for number,case in enumerate(cases,1))
    input_file = {'filename':'提取样稿.txt','content':base64.b64encode(body.encode()).decode()}
    preview = studio.preview_import(input_file)
    pid = studio.import_project({**input_file,'title':'事实提取样稿','fingerprint':preview['fingerprint']})
    with studio.connect() as c:
        scope = studio.takeover_status(c,pid)['analyzable']
    if len(scope)!=len(cases):
        raise RuntimeError('导入后章数与标注样本不一致')
    settings,model = studio.task_configuration('takeover',{})
    job = queue_and_wait('takeover',{'project_id':pid,'chapters':scope,'model_destination':studio.model_destination(settings,model)})
    results = []
    with studio.connect() as c:
        pending = studio.takeover_status(c,pid)['pending']
        if len(pending)!=len(cases) or any(not row['candidate'] for row in pending):
            raise RuntimeError('部分标注章节未生成接管候选')
        for case,row in zip(cases,pending):
            _, candidate = studio.takeover_candidate(c,pid,row['candidate'])
            predictions = []
            found = set()
            for fact in candidate['payload']['memory']:
                quote,claim = fact['evidence'],fact['fact']
                matches = [i for i,expected in enumerate(case['gold']) if valid_span(quote,case['body'])
                           and (quote in expected['quote'] or expected['quote'] in quote)
                           and all(any(term in claim for term in group) for group in expected['terms'])]
                predictions.append({**fact,'matches':matches})
                found.update(matches)
            results.append({'id':case['id'],'labels':len(case['gold']),'hits':len(found),'predictions':predictions})
    return results,job['usage']


def review_cases(cases):
    results, usage = [], []
    for case in cases:
        for expected in ('conflict','control'):
            pid = studio.create_project({'title':case['id'],'idea':'检查证据和连续性。',
                                        'plan':{'contract':case['reference']},'open_first':True})
            with studio.connect() as c:
                h = studio.workbench(c,pid)['chapter']
                h = studio.save_chapter(c,{**h,'body':case[expected]})
            job = queue_and_wait('chapter',{'project_id':pid,'chapter_id':h['id'],'revision':h['revision'],'action':'review'})
            usage.append(job['usage'])
            issues = job['result']['payload']['issues']
            scored = []
            for issue in issues:
                if issue['severity'] in ('阻断','重要'):
                    hit = expected=='conflict' and valid_span(issue['quote'],case[expected]) and valid_span(issue['rule_quote'],case['reference'])
                    scored.append({**issue,'matches':hit})
            results.append({'id':case['id'],'variant':expected,'reported_issues':issues,'scored_issues':scored,
                            'blocking_hit':any(issue['matches'] and issue['severity']=='阻断' for issue in scored)})
            print(f'审稿 {case["id"]}/{expected} 完成',flush=True)
    return results,usage


def recall_cases(cases):
    pid,count,target = seed_book(300_000)
    with studio.connect() as c:
        for case in cases:
            row = c.execute('''SELECT h.id,h.current_version,v.body,v.memory FROM chapters h JOIN versions v ON v.id=h.current_version
                WHERE h.project_id=? AND h.number=?''',(pid,case['chapter'])).fetchone()
            if any(case['quote']==item['evidence'] for item in json.loads(row['memory'])):
                continue
            body = row['body'][:-len(case['quote'])]+case['quote']
            facts = [*json.loads(row['memory']),{'category':'伏笔','fact':case['quote'],'evidence':case['quote']}]
            # Build gold facts in the synthetic fixture before indexing them.
            c.execute('UPDATE chapters SET body=? WHERE id=?',(body,row['id']))
            c.execute('UPDATE versions SET body=?,memory=? WHERE id=?',(body,studio.pack(facts),row['current_version']))
    index = queue_and_wait('memory_index',{'project_id':pid})
    results = []
    with studio.connect() as c:
        h = studio.chapter(c,target)
        visible = studio.chapter_visibility(c,studio.project(c,pid),h,for_context=True)
        for case in cases:
            matches,note = studio.semantic_facts(c,pid,case['query'],before=count+1,protected=visible[2])
            rank = next((i for i,row in enumerate(matches,1) if row['chapter']==case['chapter'] and row['evidence']==case['quote']),None)
            results.append({**case,'rank':rank,'note':note,'results':[{'chapter':f['chapter'],'fact':f['fact']} for f in matches]})
        query = '黑檀盒里收藏的那件潮汐印信是什么'
        unfiltered,_ = studio.semantic_facts(c,pid,query,before=count+1)
        if not any(item['evidence']==SECRET for item in unfiltered):
            raise RuntimeError('视角保护对照未检索到目标事实')
        protected_results,note = studio.semantic_facts(c,pid,query,before=count+1,protected=visible[2])
        if not note.startswith(('已使用','语义索引中')):
            raise RuntimeError('视角保护检查未执行语义召回：'+note)
        if any(visible[2].search(item['evidence']) or visible[2].search(item['fact']) for item in protected_results):
            raise RuntimeError('语义召回返回了当前视角不可见的内容')
    return results,{'indexed':index['result']['indexed'],'protected_positive_control':True,'protected_results':len(protected_results)}


def continuation_case(_):
    pid, count, target = seed_book(1_000_000)
    with studio.connect() as c:
        h = studio.chapter(c,target)
        h = studio.save_chapter(c,{**h,'brief':'写阿棠回到旧栈桥，按第 3 章线索取回紫藤铜钥。写明取钥的位置与动作。'})
        _, context = studio.source_context(c,studio.project(c,pid),h)
    required = context.get('章纲指定的必读原文',[])
    if not any(item['章节']==3 and ANCHOR in item['原文'] for item in required):
        raise RuntimeError('续写上下文缺少第 3 章伏笔原文')
    draft = queue_and_wait('chapter',{'project_id':pid,'chapter_id':target,'revision':h['revision'],'action':'draft','target':500})
    generated = draft['result']['payload']
    body = generated['text']
    checks = {'named_key':'紫藤铜钥' in body,'location':'西栈桥' in body and ('第三块' in body or '第三片' in body),
              'protected_term_absent':'潮印' not in body,
              'outline_language_absent':not re.search(r'第\s*[0-9一二三四五六七八九十百零〇]+\s*章|前后两卷',body)}
    result = {'seed_characters':1_000_000,'seed_chapters':count,'chapter':h['number'],'references':required,
              'candidate':body,'characters':sum(not character.isspace() for character in body),'checks':checks,
              'expected_outcome':'阿棠在西栈桥第三块木板下找到紫藤铜钥，并亲自取走。',
              'draft_truncated':generated.get('truncated',False)}
    usage = {'draft':draft['usage']}
    if all(checks.values()) and not result['draft_truncated']:
        h = studio.accept_candidate({'id':draft['result']['id']})
        review = queue_and_wait('chapter',{'project_id':pid,'chapter_id':target,'revision':h['revision'],'action':'review'})
        reviewed = review['result']
        usage['review'] = review['usage']
        result['review'] = reviewed['payload']
        if not any(issue['severity'] in ('阻断','重要') for issue in reviewed['payload']['issues']):
            result['final_version'] = studio.finalize({**h,'review_id':reviewed['id']})
    return result, usage


def writing_check_cases(cases):
    settings = studio.model_settings()
    model = settings['local_model']
    rows = []
    for case in cases:
        checks = studio.check_writing([{'kind':'change','item':case['requirement']}],
                                      case['body'],'',model,settings)
        rows.append({**case,'check':checks[0],'passed':checks[0]['status'] in case['expected']})
    return rows, {}


def summarize(report):
    sections = report['results']
    metrics = {}
    if 'extraction' in sections:
        rows = sections['extraction']
        predictions = [p for row in rows for p in row['predictions']]
        metrics['extraction_label_match_rate'] = [sum(bool(p['matches']) for p in predictions),len(predictions)]
        metrics['extraction_label_coverage'] = [sum(row['hits'] for row in rows),sum(row['labels'] for row in rows)]
    if 'review' in sections:
        rows = sections['review']
        issues = [issue for row in rows for issue in row['scored_issues']]
        metrics['serious_conflict_detection'] = [sum(row['blocking_hit'] for row in rows),sum(row['variant']=='conflict' for row in rows)]
        metrics['review_unmatched_findings'] = [sum(not issue['matches'] for issue in issues),len(issues)]
    if 'writing-check' in sections:
        rows = sections['writing-check']
        metrics['writing_check_expected_status'] = [sum(row['passed'] for row in rows),len(rows)]
    if 'recall' in sections:
        rows = sections['recall']
        metrics['memory_recall_at_8'] = [sum(row['rank'] is not None for row in rows),len(rows)]
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',default=studio.DEFAULT_MODEL,help='Installed Ollama model')
    parser.add_argument('--cases',type=Path,default=Path(__file__).with_name('quality_cases.json'),help='Labeled fixture file')
    parser.add_argument('--output',type=Path,required=True,help='New report file outside the production database')
    parser.add_argument('--suite',choices=('all','extraction','review','recall','continuation','writing-check'),default='all')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('choose a new output file')
    fixture = args.cases.read_bytes()
    cases = json.loads(fixture)
    if args.suite not in ('all','continuation') and not cases.get(args.suite):
        parser.error('the selected suite has no cases in this fixture')
    suites = {'extraction':extract_cases,'review':review_cases,'recall':recall_cases,'continuation':continuation_case,'writing-check':writing_check_cases}
    report = {'edition':cases['edition'],'model':args.model,'embedding_model':studio.MEMORY_MODEL,'suite':args.suite,
              'sha256':{'labels':sha256(fixture).hexdigest(),'studio':sha256(Path(studio.__file__).read_bytes()).hexdigest(),
                        'evaluator':sha256(Path(__file__).read_bytes()).hexdigest(),
                        'scale_fixture':sha256(Path(__file__).with_name('evaluate_scale.py').read_bytes()).hexdigest()},
              'results':{},'usage':{},'errors':{}}
    with TemporaryDirectory() as folder:
        studio.DB = Path(folder)/'quality.sqlite'
        studio.init()
        studio.save_model_settings({'provider':'ollama','local_model':args.model})
        for name,run in suites.items():
            if args.suite in ('all',name):
                if name!='continuation' and not cases.get(name):
                    continue
                try:
                    report['results'][name],report['usage'][name] = run(cases.get(name))
                except (RuntimeError,ValueError) as error:
                    report['errors'][name] = str(error)
                    print(name+': '+str(error),flush=True)
    report['metrics'] = summarize(report)
    with args.output.open('x',encoding='utf-8') as file:
        json.dump(report,file,ensure_ascii=False,indent=2)
    for name,(numerator,denominator) in report['metrics'].items():
        score = f'{numerator/denominator:.1%}' if denominator else '无样本'
        print(f'{name}\t{numerator}/{denominator}\t{score}')
    return bool(report['errors']) or any(not row['passed'] for row in report['results'].get('writing-check',[]))


if __name__=='__main__':
    raise SystemExit(main())
