import base64
import json
import re
from io import BytesIO
import tempfile
import unittest
from xml.etree import ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile, ZIP_STORED

import studio


class StudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(patch.stopall)
        patch.object(studio, 'DB', Path(folder.name) / 'studio.sqlite').start()
        studio.init()
        self.project_id = studio.create_project({'title': '十文钱', 'idea': '皇后请人写休书'})
        self.first = studio.create_chapter({'project_id': self.project_id, 'title': '缺角铜钱'})

    def save(self, chapter_id, body):
        with studio.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            h = studio.chapter(c, chapter_id)
            return studio.save_chapter(c, {**h, 'brief': '女客进门', 'body': body})

    def task(self, h, action, **options):
        return studio.run_task({'project_id': h['project_id'], 'chapter_id': h['id'], 'revision': h['revision'],
                               'action': action, **options})

    def approve_review(self, h, issues=None):
        response = {'summary': '完成', 'issues': issues or [], 'memory': [
            {'category': '事件', 'fact': '女客付了十文', 'evidence': '她放下十文钱'},
            {'category': '推测', 'fact': '无来源', 'evidence': '这句不存在'},
        ]}
        with patch.object(studio, 'generate', return_value=response):
            h['review_id'] = self.task(h, 'review')['id']

    def test_auto_writing_method_uses_author_goal_before_chapter_cues(self):
        h = self.save(self.first,'她验货后更改报价。')
        with patch.object(studio,'generate',return_value={'text':'她重新开口。','truncated':False}) as generated:
            item = self.task(h,'revise',instruction='只调整对白')
        self.assertEqual(item['payload']['writing_method']['name'],'对白分寸')
        self.assertIn('通用写法参考',generated.call_args.args[1])
        with patch.object(studio,'generate',return_value={'text':'新候选。','truncated':False}) as generated:
            item = self.task(h,'revise',instruction='调整节奏',method='')
        self.assertNotIn('writing_method',item['payload'])
        self.assertNotIn('通用写法参考',generated.call_args.args[1])

    def test_repeated_chapter_blocks_candidate_and_requires_formal_exception(self):
        body = '账房数完袋口的封签，回身向管事报数。' * 16
        first = self.save(self.first,body)
        self.approve_review(first)
        studio.finalize(first)
        second_id = studio.create_chapter({'project_id':self.project_id})
        second = self.save(second_id,'')
        with patch.object(studio,'generate',return_value={'text':body,'truncated':False}):
            candidate = self.task(second,'draft')
        self.assertEqual(candidate['payload']['duplicate']['chapter'],1)
        with self.assertRaisesRegex(ValueError,'正文与第 1 章'):
            studio.accept_candidate({'id':candidate['id']})
        second = self.save(second_id,'\n'.join(body[i:i+17] for i in range(0,len(body),17)))
        self.approve_review(second)
        with self.assertRaisesRegex(ValueError,'有意重述'):
            studio.finalize(second)
        with studio.connect() as c:
            self.assertIsNone(studio.chapter(c,second_id)['current_version'])
            duplicates = studio.writing_quality.project_duplicates(c,self.project_id)
            self.assertEqual(duplicates[0]['second']['number'],2)
        studio.finalize({**second,'repeat_reason':'另一个叙述视角完整复述交易，以便作者比较。'})
        with studio.connect() as c:
            review = json.loads(c.execute('SELECT payload FROM artifacts WHERE id=?',(second['review_id'],)).fetchone()[0])
        self.assertIn('叙述视角',review['repeat_exception']['reason'])

    def test_revise_checks_original_anchors_and_requires_confirmation_for_missed_changes(self):
        h = self.save(self.first,'青禾答应先付十五两银子。韩七把仓门重新拴好。')
        prepared = {'change':[{'item':'先交两袋粮，其余到仓再结','anchor':'青禾答应先付十五两银子。'},
                              {'item':'霍青禾烧毁账本','anchor':'青禾答应先付十五两银子。'}],
                    'keep':[{'item':'保留韩七关仓门','anchor':'一处臆造的引文'}],'beats':['先验货，再改变结算。']}
        reviewed = {'checks':[{'index':0,'status':'缺失','quote':'','detail':'还是用银子付租'},
                              {'index':1,'status':'落实','quote':'没有出现在候选的句子','detail':''}]}
        with patch.object(studio,'generate',side_effect=[prepared,{'text':h['body'],'truncated':False},reviewed]) as model:
            candidate = self.task(h,'revise',instruction='先交两袋粮，其余到仓再结。保留韩七关仓门。',quality=True)
        checks = candidate['payload']['quality']['checks']
        self.assertEqual(checks[0]['anchor'],'青禾答应先付十五两银子。')
        self.assertEqual(checks[0]['status'],'缺失')
        self.assertEqual(checks[1]['anchor'],'')
        self.assertEqual(checks[1]['status'],'待核对')
        self.assertEqual(model.call_args_list[1].args[1]['本次写作清单']['必须落实'],['先交两袋粮，其余到仓再结'])
        with self.assertRaisesRegex(ValueError,'未落实'):
            studio.accept_candidate({'id':candidate['id']})
        self.assertEqual(studio.accept_candidate({'id':candidate['id'],'quality_confirmed':True})['body'],h['body'])

    def test_local_edit_detects_exact_repeated_boundary(self):
        repeated = '韩七将秤砣收进布袋，又在北岭驿仓的封条上按下手印。'
        warning = studio.writing_quality.repeated_seam(repeated+'客人出门。',before='第一笔交割完。'+repeated)
        self.assertIn('北岭驿仓',warning)
        self.assertEqual(studio.writing_quality.repeated_seam('她点点头。',before='她点点头。'),'')
        self.assertIn('北岭驿仓',studio.writing_quality.repeated_passage(repeated+'客人出门。'+repeated))

    def test_targeted_candidate_repair_keeps_source_and_surrounding_text(self):
        h = self.save(self.first,'韩七关好了门。')
        candidate_text = '青禾卸两袋粮。收条留在桌上。韩七去开仓。收条留在桌上。'
        missed = {'kind':'change','item':'余粮到仓再结','status':'缺失','anchor':'','detail':'尚未交代余粮。','quote':''}
        with studio.connect() as c:
            key = studio.workbench(c,self.project_id,h['id'])['readiness']['key']
            source = studio.insert_chapter_artifact(c,self.project_id,h['id'],'draft',h['revision'],key,
                {'text':candidate_text,'append':True,'quality':{'checks':[missed]}},'fixture')
        repair = {'line':2,'replacement':'收条留在桌上，写着余粮到仓再结。'}
        checked = {'checks':[{'index':0,'status':'落实','quote':'余粮到仓再结','detail':''}]}
        with patch.object(studio,'generate',side_effect=[repair,checked]):
            new = self.task(h,'revise',repair_candidate=source,repair_check=0)
        self.assertTrue(new['payload']['append'])
        self.assertEqual(new['payload']['text'],'青禾卸两袋粮。收条留在桌上，写着余粮到仓再结。韩七去开仓。收条留在桌上。')
        self.assertEqual(new['payload']['quality']['checks'][0]['status'],'落实')
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,h['id'])['body'],h['body'])
            row = c.execute('SELECT * FROM artifacts WHERE id=?',(source,)).fetchone()
            self.assertEqual(studio.decode_artifact(row)['payload']['text'],candidate_text)
        invalid = {'line':999,'replacement':'补一处。'}
        with patch.object(studio,'generate',return_value=invalid),self.assertRaisesRegex(ValueError,'可修位置'):
            self.task(h,'revise',repair_candidate=source,repair_check=0)
        changed = self.save(self.first,'作者重写了正文。')
        with self.assertRaisesRegex(ValueError,'候选已过期'):
            self.task(changed,'revise',repair_candidate=source,repair_check=0)

    def test_repetition_report_includes_edited_draft_with_distinct_formal_version(self):
        first = self.save(self.first,'门没有关。')
        self.approve_review(first)
        studio.finalize(first)
        body = '账房数完袋口的封签，回身向管事报数。' * 16
        second = self.save(studio.create_chapter({'project_id':self.project_id}),body)
        self.approve_review(second)
        studio.finalize(second)
        changed = self.save(self.first,body)
        with studio.connect() as c:
            report = studio.writing_quality.project_duplicates(c,self.project_id)
        self.assertEqual([(row['first']['edition'],row['second']['edition']) for row in report],[('草稿','正式稿')])
        with patch.object(studio,'generate',return_value={'text':body,'truncated':False}):
            candidate = self.task(changed,'revise',instruction='调整旁白')
        self.assertEqual(candidate['payload']['duplicate']['chapter'],2)

    def test_selected_edit_checks_nearby_preservation_and_leaves_outside_untouched(self):
        prefix = '韩七把仓门关好。'
        source = '青禾在账上记了十五两。'
        suffix = '门外还有一车未到。'
        h = self.save(self.first,prefix+source+suffix)
        prepared = {'change':[],'keep':[{'item':'保留韩七关仓门','anchor':''}],'beats':[]}
        reviewed = {'checks':[{'index':0,'status':'落实','quote':prefix,'detail':''}]}
        replacement = '青禾留下两袋粮，韩七按数收好。'
        with patch.object(studio,'generate',side_effect=[prepared,{'text':replacement,'truncated':False},reviewed]) as model:
            item = self.task(h,'revise',instruction='保留韩七关仓门。',selection=[len(prefix),len(prefix+source)],quality=True)
        checks = item['payload']['quality']['checks']
        self.assertEqual([(check['kind'],check['status'],check['quote']) for check in checks],[('keep','落实',prefix)])
        self.assertEqual(model.call_args_list[1].args[1]['当前草稿'],{'选区前文':prefix,'选区后文':suffix})
        self.assertEqual(studio.accept_candidate({'id':item['id']})['body'],prefix+replacement+suffix)

    def test_writing_checks_do_not_swallow_budget_pause(self):
        context = {'本章':{'章纲':'女客进门','场景':[]},'已确认的创作设定':{},'上一章结尾':''}
        requirements = [{'kind':'change','item':'女客进门','anchor':''}]
        with patch.object(studio,'generate',side_effect=studio.TaskStopped('达到预算')):
            with self.assertRaises(studio.TaskStopped):
                studio.prepare_writing(context,'','','draft','fixture',{})
            with self.assertRaises(studio.TaskStopped):
                studio.check_writing(requirements,'','', 'fixture',{})

    def test_numbered_evidence_keeps_literal_text_and_rejects_out_of_scope_citations(self):
        items = [{'item':'余粮到仓再结','kind':'change'},{'item':'保留韩七关仓门','kind':'keep'},
                 {'item':'卸下两袋粮','kind':'change'},{'item':'确立到期时间','kind':'change'},
                 {'item':'发放收据','kind':'change'},{'item':'余粮到仓再结','kind':'change'}]
        draft = '“余粮到仓再结。”青禾点头。'
        before = '韩七关好仓门。'
        output = {'checks':[
            {'index':0,'status':'落实','line':1,'detail':''},
            {'index':1,'status':'落实','line':3,'detail':''},
            {'index':2,'status':'落实','line':3,'detail':''},
            {'index':3,'status':'冲突','line':999,'detail':''},
            {'index':4,'status':'缺失','line':0,'detail':''},
            {'index':5,'status':'缺失','line':1,'detail':''}]}
        with patch.object(studio,'generate',return_value=output) as model:
            rows = studio.check_writing(items,draft,'','fixture',{},neighbors=(before,''))
        self.assertEqual(model.call_args.args[1]['候选正文'][0],[1,'“余粮到仓再结。”'])
        self.assertEqual(rows[0]['quote'],'“余粮到仓再结。”')
        self.assertEqual(rows[1]['quote'],before)
        self.assertEqual([row['evidence_source'] for row in rows],
                         ['候选正文','未改动的选区前文','','','','候选正文'])
        self.assertEqual([(row['status'],row['quote']) for row in rows[2:]],
                         [('待核对',''),('待核对',''),('缺失',''),('待核对','“余粮到仓再结。”')])

    def test_model_monitor_reconciles_new_and_historical_usage(self):
        h = self.save(self.first,'雨落在渡口。')
        request = {'kind':'chapter','request_id':'监控测试','input':{'project_id':self.project_id,
                   'chapter_id':h['id'],'revision':h['revision'],'action':'draft'}}
        with patch.object(studio,'start_ai_worker'):
            job = studio.queue_task(request)
        studio.save_monitor_trace({'project_id':self.project_id,'days':14})
        with studio.connect() as c:
            c.execute('INSERT INTO ai_usage(job_id,estimated,tokens,created) VALUES(?,?,?,?)',
                      (job,100,11,studio.timestamp()))
            usage = c.execute('INSERT INTO ai_usage(job_id,estimated,created) VALUES(?,?,?)',
                              (job,100,studio.timestamp())).lastrowid
            call = studio.model_monitor.start(c,job={'id':job,'project_id':self.project_id},usage_id=usage,
                      provider='api',destination='local-test',model='fixture',category='text',
                      messages=[{'role':'user','content':'测试密钥 private-token'}],secret='private-token')
            studio.model_monitor.finish(c,call,took_ms=25,status='received',usage={'input':8,'output':4,'total':12},
                                       output='结果 private-token',secret='private-token')
            report = studio.model_monitor.dashboard(c,{'kind':['draft']})
            self.assertEqual(report['totals']['range']['calls'],2)
            self.assertEqual(report['totals']['range']['tokens'],23)
            self.assertEqual(report['days'][0]['tokens'],23)
            self.assertEqual(report['timing'],{'p50':25,'p95':25,'samples':1})
            detail = studio.model_monitor.detail(c,'call-'+str(call))
            self.assertNotIn('private-token',json.dumps(detail))
            self.assertIn('output',detail)
        studio.save_monitor_trace({'project_id':self.project_id,'days':0,'clear':True})
        with studio.connect() as c:
            self.assertNotIn('input',studio.model_monitor.detail(c,'call-'+str(call)))
            self.assertEqual(studio.model_monitor.dashboard(c,{})['totals']['range']['tokens'],23)

    def test_auto_method_only_uses_reviewed_lab_step_for_local_model(self):
        reviewed = {'id':'4:0','name':'分阶段任务推进','steps':['根据反馈调整后续计划','来源故事的完整段落']}
        with patch.object(studio,'method_options',return_value=[reviewed]) as library:
            cloud = studio.choose_writing_method('draft','','分批盘点物资','',False)
            library.assert_not_called()
            local = studio.choose_writing_method('draft','','分批盘点物资','',True)
        self.assertNotIn('source',cloud)
        self.assertEqual(local['id'],'4:0')
        self.assertIn('根据反馈调整后续计划',local['steps'])
        self.assertNotIn('来源故事的完整段落',local['steps'])

    def test_delete_tail_draft_and_merge_volume_preserve_earlier_text(self):
        first = self.save(self.first,'要保留的初稿。')
        volume = {'start':studio.save_volume({'project_id':self.project_id,'title':'第二卷'}),
                  'title':'第二卷','goal':''}
        second = self.save(studio.create_chapter({'project_id':self.project_id}),'要删除的草稿。')
        with self.assertRaisesRegex(ValueError,'末尾'):
            studio.delete_tail_chapter(first)
        studio.remove_volume({'project_id':self.project_id,'start':volume['start'],'previous':volume})
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,second['id'])['body'],'要删除的草稿。')
            self.assertEqual(len(studio.project_volumes(c,self.project_id)),1)
        studio.delete_tail_chapter(second)
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,first['id'])['body'],'要保留的初稿。')
            self.assertEqual(len(studio.workbench(c,self.project_id)['chapters']),1)
            self.assertEqual(studio.workbench(c,self.project_id,second['id'],resume=True)['chapter']['id'],first['id'])
            with self.assertRaises(ValueError):
                studio.workbench(c,self.project_id,second['id'])

    def test_trash_preserves_draft_and_refuses_active_task(self):
        h = self.save(self.first,'作者原稿。')
        request = {'kind':'chapter','request_id':'回收站验证','input':{'project_id':self.project_id,
                   'chapter_id':h['id'],'revision':h['revision'],'action':'draft'}}
        data = {'id':self.project_id,'title':'十文钱'}
        with patch.object(studio,'start_ai_worker'):
            job = studio.queue_task(request)
        with self.assertRaisesRegex(ValueError,'AI 任务'):
            studio.trash_project(data)
        studio.update_ai_task({'id':job,'action':'cancel'})
        studio.trash_project(data)
        with studio.connect() as c:
            self.assertEqual(studio.project_list(c),[])
            with self.assertRaisesRegex(ValueError,'回收站'):
                studio.save_chapter(c,h)
        studio.restore_trashed_project(data)
        with studio.connect() as c:
            self.assertEqual(studio.workbench(c,self.project_id)['chapter']['body'],'作者原稿。')

    def test_reader_expectations_require_evidence_and_enter_context_in_due_range(self):
        p=self.project_id
        h=self.save(self.first,'她放下十文钱。')
        self.approve_review(h)
        version=studio.finalize(h)
        expectation={'project_id':p,'kind':'读者期待','state':'已建立','title':'钱袋的来历','detail':'交代钱袋为何失踪',
                     'source_version':version,'evidence':'她放下十文钱。','due_start':2,'due_end':3}
        with self.assertRaisesRegex(ValueError,'延期或取消说明'):
            studio.save_asset({**expectation,'state':'已延期'})
        studio.save_asset(expectation)
        second=studio.create_chapter({'project_id':p})
        with studio.connect() as c:
            context=studio.workbench(c,p,second)['readiness']['context']
            item=next(item for item in context['本章关联资料（计划项并非正式事实）'] if item['类型']=='读者期待')
            self.assertEqual(item['预计兑现章'],[2,3])
            self.assertIn('钱袋的来历',[i['title'] for i in studio.completion_report(c,p)['open_threads']])
            backup=studio.project_backup(c,p)
        restored=studio.restore_backup({'backup':backup})
        with studio.connect() as c:
            self.assertEqual(studio.project_assets(c,restored)[0]['expectation']['due_end'],3)

    def test_branch_trial_and_apply_keep_formal_memory_separate(self):
        p=self.project_id
        original=self.save(self.first,'她放下十文钱。')
        self.approve_review(original)
        version=studio.finalize(original)
        data={'project_id':p,'chapter_id':self.first,'chapter_revision':original['revision'],'name':'另一条路'}
        branch=studio.save_plot_branch(data)
        studio.save_plot_branch({'project_id':p,'id':branch,'revision':1,'brief':'她提出换一条路','body':''})
        response={'message':{'content':studio.pack({'body':'她悄悄改走东街。','ideas':[{'kind':'事件','text':'改走东街'}]})},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',return_value=response):
            task=studio.queue_task({'kind':'branch','request_id':'分支试写','input':{'project_id':p,'id':branch}})
            studio.ai_worker()
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,task)['status'],'done')
            self.assertEqual(studio.chapter(c,self.first)['body'],original['body'])
            self.assertNotIn('东街',studio.export_text(c,p,'txt')['text'])
            candidate=studio.plot_branch_list(c,p,self.first)[0]
            self.assertEqual(candidate['ideas'][0]['kind'],'事件')
            backup=studio.project_backup(c,p)
        copy=studio.restore_backup({'backup':backup})
        with studio.connect() as c:
            copied=studio.workbench(c,copy)['chapter']
            copied_branch=studio.plot_branch_list(c,copy,copied['id'])[0]
        studio.save_plot_branch({'project_id':copy,'id':copied_branch['id'],'revision':copied_branch['revision'],'action':'apply'})
        studio.save_plot_branch({'project_id':p,'id':branch,'revision':candidate['revision'],'action':'apply'})
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,self.first)['current_version'],version)
            self.assertIn('东街',studio.chapter(c,self.first)['body'])
            self.assertEqual(studio.project_memory(c,p,'东街'),[])

    def test_global_assistant_evidence_and_lock_are_enforced(self):
        p=self.project_id
        h=self.save(self.first,'她放下十文钱。')
        self.approve_review(h)
        studio.finalize(h)
        with studio.connect() as c:
            original=studio.project(c,p)
        studio.lock_plan_fields({'project_id':p,'revision':original['revision'],'previous':[],'fields':['world']})
        with self.assertRaisesRegex(ValueError,'解锁'):
            studio.save_project({**original,'plan':{**original['plan'],'world':'覆盖锁定设定'}})
        response={'answer':'第 1 章有付款证据。','citations':[{'part':'1','quote':'她放下十文钱。'},{'part':'1','quote':'虚构引文'}],
                  'changes':[{'target':'plan:world','new':'禁止采用','reason':'无关'},
                             {'target':'chapter:1','new':'写清她放下钱的原因','reason':'补上人物动机'}]}
        request={'kind':'assistant','request_id':'核查设定提案','input':{'project_id':p,'mode':'proposal','start':1,'question':'请读第 1 章并补章纲'}}
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',return_value={'message':{'content':studio.pack(response)},'done_reason':'stop'}):
            task=studio.queue_task(request)
            studio.ai_worker()
        with studio.connect() as c:
            job=studio.task_public(c,task,True)
            self.assertEqual(job['status'],'done',job['error'])
            report=studio.project_assistant_report(c,p,job['result'])
            self.assertEqual(len(report['payload']['citations']),1)
            self.assertEqual(len(report['payload']['changes']),1)
        studio.apply_assistant_changes({'project_id':p,'id':job['result'],'indices':[0]})
        with studio.connect() as c:
            self.assertIn('放下钱的原因',studio.chapter(c,self.first)['brief'])
            self.assertEqual(studio.chapter(c,self.first)['body'],h['body'])

    def test_restore_official_version_also_restores_formal_memory_and_marks(self):
        p=self.project_id
        secret=studio.save_secret({'project_id':p,'title':'付款含义','truth':'老板知道密令','reader_from':8})
        old=self.save(self.first,'她放下十文钱。')
        self.approve_review(old)
        prior=studio.finalize(old)
        studio.save_memory_restriction({'project_id':p,'version':prior,'position':0,'secret_id':secret})
        fresh=self.save(self.first,'她把钱收了回去。')
        self.approve_review(fresh)
        current_version=studio.finalize(fresh)
        restored=studio.restore_formal_version({'project_id':p,'chapter_id':self.first,'revision':fresh['revision'],
                                                'current_version':current_version,'version':prior})
        with studio.connect() as c:
            self.assertNotEqual(restored,prior)
            self.assertEqual(studio.chapter(c,self.first)['current_version'],restored)
            self.assertEqual(studio.project_memory(c,p,'十文')[0]['secret_id'],secret)

    def test_author_writing_rules_block_locked_removal_and_forbidden_finalization(self):
        p=self.project_id
        h=self.save(self.first,'她放下十文钱。然后离开。')
        studio.save_writing_rule({'project_id':p,'chapter_id':h['id'],'kind':'保留原句','value':'她放下十文钱。'})
        studio.save_writing_rule({'project_id':p,'kind':'禁用词句','value':'然后离开'})
        with self.assertRaisesRegex(ValueError,'锁定原句'):
            self.save(h['id'],'她走远了。')
        with patch.object(studio,'generate') as generate:
            report=self.task(h,'review')
            generate.assert_not_called()
        self.assertEqual(report['payload']['issues'][0]['severity'],'阻断')
        with self.assertRaisesRegex(ValueError,'禁用词句'):
            studio.finalize({**h,'review_id':report['id']})

    def test_model_route_respects_separate_saved_prices(self):
        p=self.project_id
        studio.save_model_settings({'provider':'api','api_model':'api-main','api_key':'fixture','base_url':'https://example.invalid/v1',
             'routes':{'review':{'provider':'api','model':'api-review'},'writing':{'provider':'ollama','model':'local-write'}}})
        self.assertEqual(studio.task_configuration('chapter',{'action':'review'})[1],'api-review')
        self.assertEqual(studio.task_configuration('chapter',{'action':'draft'})[1],'local-write')
        for model,price in [('api-main','2'),('api-review','5')]:
            studio.save_cost_budget({'project_id':p,'currency':'USD','priced_model':model,
                                     'limits':{'total':'10'},'rates':{'input':price,'output':price}})
        with studio.connect() as c:
            self.assertEqual(studio.public_cost_budget(c,p,'api-main')['rates']['input'],'2')
            self.assertEqual(studio.public_cost_budget(c,p,'api-review')['rates']['input'],'5')

    def test_automatic_single_gap_planning_preserves_existing_title(self):
        p=self.project_id
        with studio.connect() as c:
            project=studio.project(c,p)
        studio.save_project({**project,'plan':{**project['plan'],'contract':'留下原信。'}})
        with studio.connect() as c:
            options=studio.automatic_options(c,p)
        self.assertEqual(options['fill_chapter'],self.first)
        candidate={'chapters':[{'title':'模型另起的名称','brief':'看信的人先发现信封松开。',
                                'scenes':[{'name':'看信','goal':'查看来信','change':'发现封口破损'}]}]}
        with patch.object(studio,'generate',return_value=candidate):
            item=studio.generate_rolling({'project_id':p,'fill_chapter':self.first})
        self.assertEqual(studio.accept_rolling({'project_id':p,'id':item,'chapters':candidate['chapters']}),[self.first])
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,self.first)['title'],'缺角铜钱')
            self.assertEqual(studio.automatic_options(c,p)['chapters'][0]['id'],self.first)

    def test_merging_formal_memory_into_a_named_asset_is_idempotent(self):
        p=self.project_id
        h=self.save(self.first,'她放下十文钱。')
        self.approve_review(h)
        version=studio.finalize(h)
        asset=studio.save_asset({'project_id':p,'kind':'事件','state':'计划','title':'付款','detail':'记录当事人的付款行为'})
        fact={'project_id':p,'version':version,'position':0,'asset_id':asset}
        self.assertEqual(studio.link_asset_fact(fact),asset)
        self.assertEqual(studio.link_asset_fact(fact),asset)
        with studio.connect() as c:
            items=studio.project_assets(c,p)
            self.assertEqual(len(items),1)
            self.assertEqual(len(items[0]['observations']),1)
            self.assertTrue(items[0]['observations'][0]['valid'])

    def test_finalized_memory_drives_next_chapter_and_exports_formal_only(self):
        first = self.save(self.first, '她放下十文钱。')
        second_id = studio.create_chapter({'project_id': self.project_id})
        with studio.connect() as c:
            self.assertIn('请先定稿', studio.workbench(c, self.project_id, second_id)['readiness']['error'])
        self.approve_review(first)
        version = studio.finalize(first)
        self.assertEqual(studio.finalize(first), version)
        self.save(second_id, '这段还没定稿。')
        with studio.connect() as c:
            context = studio.workbench(c, self.project_id, second_id)['readiness']['context']
            self.assertEqual(context['上一章结尾'], '她放下十文钱。')
            self.assertEqual([f['fact'] for f in context['已核验的近章事实']], ['女客付了十文'])
            self.assertNotIn('还没定稿', studio.export_text(c, self.project_id, 'md')['text'])

    def test_explicit_old_chapter_and_locked_rule_are_in_generation_context(self):
        p = self.project_id
        first = self.save(self.first, '她放下十文钱。铜纽扣藏在门框。')
        self.approve_review(first)
        version = studio.finalize(first)
        point = studio.save_asset({'project_id':p,'kind':'伏笔','state':'已埋设','title':'铜纽扣','detail':'找出铜纽扣',
                                   'source_version':version,'evidence':'铜纽扣藏在门框。'})
        rule = studio.save_asset({'project_id':p,'kind':'规则','state':'已确认','title':'密道','detail':'日落之后只能步行。'})
        studio.lock_asset({'project_id':p,'id':rule,'revision':1,'locked':True})
        with self.assertRaisesRegex(ValueError,'锁定'):
            studio.save_asset({'project_id':p,'id':rule,'revision':2,'kind':'规则','state':'已确认','title':'密道','detail':'可飞行。'})
        with self.assertRaisesRegex(ValueError,'原句'):
            studio.save_asset({'project_id':p,'id':point,'revision':1,'kind':'伏笔','state':'已回收','title':'铜纽扣','detail':'回收',
                               'source_version':version,'evidence':'铜纽扣藏在门框。'})
        second_id=studio.create_chapter({'project_id':p})
        with studio.connect() as c:
            second=studio.chapter(c,second_id)
            second=studio.save_chapter(c,{**second,'brief':'回收第一章的铜纽扣'})
            context=studio.workbench(c,p,second_id)['readiness']['context']
        self.assertIn('铜纽扣藏在门框',context['章纲指定的必读原文'][0]['原文'])
        self.assertEqual(len(context['本章关联资料（计划项并非正式事实）']),2)
        with patch.object(studio,'generate',return_value={'text':'她摸向门框。','truncated':False}) as drafted:
            self.task(second,'draft')
        writing_context = drafted.call_args.args[1]
        self.assertIn('铜纽扣藏在门框',writing_context['章纲指定的前文原句'][0])
        self.assertEqual(writing_context['本章']['章纲'],'回收前文的铜纽扣')
        self.assertEqual(context['本章']['章纲'],'回收第一章的铜纽扣')

    def test_character_state_context_uses_latest_visible_state_and_keeps_source_on_restore(self):
        p=self.project_id
        person=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'阿棠','aliases':'棠姑娘','detail':'渡口船工'})
        other=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'老周','detail':'城里信使'})
        first=self.save(self.first,'棠姑娘已经抵达北渡口。')
        self.approve_review(first)
        source=studio.finalize(first)
        event=studio.save_asset({'project_id':p,'kind':'事件','state':'已发生','title':'抵达渡口','detail':'阿棠抵达渡口',
                                 'source_version':source,'evidence':'棠姑娘已经抵达北渡口。'})
        location={'project_id':p,'character_id':person,'kind':'位置','start':2,'value':'已抵达北渡口',
                  'source_version':source,'evidence':'棠姑娘已经抵达北渡口。','event_id':event}
        studio.save_character_state({**location,'start':1,'value':'先在南岸','source_version':None,'evidence':'','event_id':None})
        with self.assertRaisesRegex(ValueError,'早于生效章节'):
            studio.save_character_state({**location,'start':1})
        active=studio.save_character_state(location)
        with self.assertRaisesRegex(ValueError,'已有同类型'):
            studio.save_character_state(location)
        studio.save_character_state({**location,'start':3,'value':'未来会在城里','source_version':None,'evidence':'','event_id':None})
        studio.save_character_state({'project_id':p,'character_id':other,'kind':'位置','start':1,'value':'在西城门'})
        studio.save_secret({'project_id':p,'title':'虎符的下落','truth':'虎符仍在她手里','markers':'虎符','reader_from':4})
        studio.save_character_state({'project_id':p,'character_id':person,'kind':'资源与持有物','start':2,'value':'虎符仍在她手里'})
        second=studio.create_chapter({'project_id':p})
        with studio.connect() as c:
            h=studio.chapter(c,second)
            studio.save_chapter(c,{**h,'brief':'棠姑娘寻找渡船'})
            ready=studio.workbench(c,p,second)['readiness']
            states=ready['context']['本章生效的人物动态状态']
            self.assertEqual([(item['人物'],item['状态']) for item in states],[('阿棠','已抵达北渡口')])
            self.assertEqual(states[0]['原文'],location['evidence'])
            backup=studio.project_backup(c,p)
        restored=studio.restore_backup({'backup':backup})
        with studio.connect() as c:
            copied=next(item for item in studio.project_character_states(c,restored) if item['value']==location['value'])
            self.assertTrue(copied['valid'])
            self.assertNotEqual(copied['source_version'],source)
            self.assertEqual(copied['event_title'],'抵达渡口')
        studio.save_character_state({**location,'id':active,'revision':1,'value':'正停在北渡口'})
        with studio.connect() as c:
            self.assertNotEqual(studio.workbench(c,p,second)['readiness']['key'],ready['key'])

    def test_character_state_blocks_stale_latest_source_until_author_repairs(self):
        p=self.project_id
        person=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'阿棠','detail':'渡口船工'})
        first=self.save(self.first,'阿棠在北渡口等船。')
        self.approve_review(first)
        version=studio.finalize(first)
        state={'project_id':p,'character_id':person,'kind':'位置','start':2,'value':'北渡口',
               'source_version':version,'evidence':'阿棠在北渡口等船。'}
        item=studio.save_character_state(state)
        second=studio.create_chapter({'project_id':p})
        with studio.connect() as c:
            h=studio.chapter(c,second)
            studio.save_chapter(c,{**h,'pov':person})
        first=self.save(self.first,'阿棠改到南渡口等船。')
        self.approve_review(first)
        new_version=studio.finalize(first)
        with studio.connect() as c:
            blocked=studio.workbench(c,p,second)
            self.assertIn('出处已失效',blocked['readiness']['error'])
            self.assertFalse(blocked['character_states'][0]['valid'])
        studio.save_character_state({**state,'id':item,'revision':1,'value':'南渡口',
                                     'source_version':new_version,'evidence':'阿棠改到南渡口等船。'})
        with studio.connect() as c:
            context=studio.workbench(c,p,second)['readiness']['context']
            self.assertEqual(context['本章生效的人物动态状态'][0]['状态'],'南渡口')

    def test_character_state_matching_does_not_confuse_overlapping_names(self):
        p=self.project_id
        for name,location in [('小明','西码头'),('张小明','车站'),('鹤','东码头')]:
            person=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':name,'detail':'人物档案'})
            studio.save_character_state({'project_id':p,'character_id':person,'kind':'位置','start':1,'value':location})
        with studio.connect() as c:
            h=studio.chapter(c,self.first)
            studio.save_chapter(c,{**h,'body':'张小明在站台上等人。出场人物：张小明、鹤。'})
            context=studio.workbench(c,p,self.first)['readiness']['context']
            self.assertEqual({item['人物'] for item in context['本章生效的人物动态状态']},{'张小明','鹤'})

    def test_import_export_and_restore_preserve_project_data(self):
        raw = '# 归舟\n\n## 第一卷 水巷\n\n### 第一章 旧信\n正文一。\n\n## 第二卷 城门\n\n### 第二章 来人\n正文二。\n'.encode('gb18030')
        data={'filename':'原作.md','encoding':'gb18030','content':base64.b64encode(raw).decode()}
        preview=studio.preview_import(data)
        self.assertEqual([v['start'] for v in preview['volumes']],[1,2])
        with self.assertRaisesRegex(ValueError,'重新预览'):
            studio.import_project({**data,'title':'归舟','fingerprint':'wrong'})
        p=studio.import_project({**data,'title':'归舟','fingerprint':preview['fingerprint']})
        with studio.connect() as c:
            bench=studio.workbench(c,p)
            self.assertIn('正文一',bench['chapter']['body'])
            scoped=studio.export_text(c,p,'txt','volume',2,'draft')['text']
            self.assertIn('正文二',scoped)
            self.assertNotIn('正文一',scoped)
        first=self.save(bench['chapter']['id'],'她放下十文钱。')
        self.approve_review(first)
        version=studio.finalize(first)
        studio.save_asset({'project_id':p,'kind':'事件','state':'已发生','title':'付款','detail':'客人支付十文',
                           'source_version':version,'evidence':'她放下十文钱。'})
        with studio.connect() as c:
            second_id=studio.workbench(c,p)['chapters'][1]['id']
        second=self.save(second_id,'她从城门走来。')
        self.approve_review(second)
        with studio.connect() as c:
            backup=studio.project_backup(c,p)
        restored=studio.restore_backup({'backup':backup})
        self.assertNotEqual(p,restored)
        with studio.connect() as c:
            self.assertEqual(c.execute('SELECT content FROM source_files WHERE project_id=?',(restored,)).fetchone()[0],raw)
            restored_asset=studio.project_assets(c,restored)[0]
            self.assertNotEqual(restored_asset['source_version'],version)
            self.assertTrue(restored_asset['source_valid'])
            self.assertIn('十文',studio.project_memory(c,restored,'十文')[0]['fact'])
            copied=studio.workbench(c,restored)
            self.assertEqual(copied['chapter']['number'],2)
            review=next(a for a in copied['artifacts'] if a['kind']=='review')
            self.assertEqual(review['context_key'],copied['readiness']['key'])

    def old_manuscript_fixture(self):
        raw='第一章 旧信\n铜钥匙留在门边。\n第二章 抵岸\n阿棠在北渡口停船。\n她把湿信封压在灯座下。\n'.encode()
        data={'filename':'走水路.txt','content':base64.b64encode(raw).decode()}
        preview=studio.preview_import(data)
        pid=studio.import_project({**data,'title':'走水路','fingerprint':preview['fingerprint']})
        with studio.connect() as c:
            scope=studio.takeover_status(c,pid)['analyzable']
        settings,model=studio.task_configuration('takeover',{})
        request={'kind':'takeover','request_id':'旧稿分析','input':{'project_id':pid,'chapters':scope,
                  'model_destination':studio.model_destination(settings,model)}}
        return pid,raw,request

    def test_takeover_resumes_and_requires_ordered_author_confirmation(self):
        pid,raw,request=self.old_manuscript_fixture()
        calls=[]
        def ollama(path,payload):
            context=json.loads(payload['messages'][1]['content'])
            calls.append(context['章号'])
            if context['章号']==2:
                studio.update_ai_task({'id':job,'action':'pause'})
            items=[{'category':'事件','fact':'钥匙放在门边','evidence':'铜钥匙留在门边。'}] if context['章号']==1 else [
                   {'category':'人物状态','fact':'阿棠已停船','evidence':'阿棠在北渡口停船。'},
                   {'category':'伏笔','fact':'湿信暂放灯下','evidence':'她把湿信封压在灯座下。'},
                   {'category':'事件','fact':'信已烧毁','evidence':'不存在的引文'}]
            return {'message':{'content':studio.pack({'facts':items})},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',side_effect=ollama):
            job=studio.queue_task(request)
            studio.ai_worker()
            with studio.connect() as c:
                status=studio.takeover_status(c,pid)
                first=status['pending'][0]['candidate']
                self.assertIsNotNone(first)
                self.assertIsNone(status['pending'][1]['candidate'])
                self.assertEqual(studio.task_public(c,job)['status'],'paused')
                self.assertEqual(studio.project_memory(c,pid,''),[])
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
        self.assertEqual(calls,[1,2])
        with studio.connect() as c:
            status=studio.takeover_status(c,pid)
            second=status['pending'][1]['candidate']
            self.assertEqual(studio.task_public(c,job)['progress'],{'completed':2,'total':2})
            self.assertEqual(len(studio.takeover_candidate(c,pid,second)[1]['payload']['memory']),2)
        with self.assertRaisesRegex(ValueError,'先确认前章'):
            studio.accept_takeover({'project_id':pid,'id':second,'memory_indices':[0]})
        with self.assertRaisesRegex(ValueError,'先确认'):
            studio.continue_takeover({'project_id':pid})
        v=studio.accept_takeover({'project_id':pid,'id':first,'memory_indices':[0]})
        self.assertEqual(studio.accept_takeover({'project_id':pid,'id':first,'memory_indices':[0]}),v)
        studio.accept_takeover({'project_id':pid,'id':second,'memory_indices':[0]})
        opened=studio.continue_takeover({'project_id':pid})
        self.assertEqual(studio.continue_takeover({'project_id':pid}),opened)
        with studio.connect() as c:
            bench=studio.workbench(c,pid,opened)
            context=bench['readiness']['context']
            self.assertEqual(bench['chapter']['number'],3)
            self.assertIn('湿信封压在灯座下',context['上一章结尾'])
            self.assertEqual([item['fact'] for item in context['已核验的近章事实']],['钥匙放在门边','阿棠已停船'])
            self.assertEqual(c.execute('SELECT content FROM source_files WHERE project_id=?',(pid,)).fetchone()[0],raw)
            backup=studio.project_backup(c,pid)
        restored=studio.restore_backup({'backup':backup})
        with studio.connect() as c:
            self.assertEqual(studio.takeover_status(c,restored)['settled'],2)

    def test_takeover_rejects_obsolete_candidate_and_discards_results_after_edit(self):
        pid,_,request=self.old_manuscript_fixture()
        first,second=[item['id'] for item in request['input']['chapters']]
        def ollama(path,payload):
            scope=json.loads(payload['messages'][1]['content'])
            if scope['章号']==2:
                self.save(second,'作者补写场景。')
            return {'message':{'content':'{"facts":[]}'},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',side_effect=ollama):
            job=studio.queue_task(request)
            studio.ai_worker()
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,job)['status'],'failed')
            pending=studio.takeover_status(c,pid)['pending']
            candidate=pending[0]['candidate']
            self.assertIsNone(pending[1]['candidate'])
        self.save(first,'作者重写了第一章。')
        with self.assertRaisesRegex(ValueError,'正文已改变'):
            studio.accept_takeover({'project_id':pid,'id':candidate,'memory_indices':[]})

    def test_takeover_empty_imported_chapter_is_a_blocker_before_more_old_text(self):
        raw='第一章 钥匙\n她放下十文钱。\n第二章 空白\n第三章 归家\n她回家了。\n'.encode()
        data={'filename':'断章.txt','content':base64.b64encode(raw).decode()}
        preview=studio.preview_import(data)
        pid=studio.import_project({**data,'title':'断章','fingerprint':preview['fingerprint']})
        with studio.connect() as c:
            first=studio.workbench(c,pid)['chapter']
        self.approve_review(first)
        studio.finalize(first)
        with studio.connect() as c:
            status=studio.takeover_status(c,pid)
            self.assertEqual(status['blocker']['number'],2)
            self.assertFalse(status['can_continue'])

    def test_takeover_cannot_resume_over_replacement_task(self):
        pid,_,request=self.old_manuscript_fixture()
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',side_effect=ValueError('测试中断')):
            first=studio.queue_task(request)
            studio.ai_worker()
            replacement=studio.queue_task({**request,'request_id':'重新分析'})
            with self.assertRaisesRegex(ValueError,'已有旧稿分析任务'):
                studio.update_ai_task({'id':first,'action':'resume'})
            studio.update_ai_task({'id':replacement,'action':'cancel'})
            studio.update_ai_task({'id':first,'action':'resume'})
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,first)['status'],'queued')

    def test_viewpoint_filters_secrets_before_ai_and_blocks_early_reveal(self):
        p=self.project_id
        truth='沈遥就是夜鸦'
        first=self.save(self.first,'她放下十文钱。'+truth+'。')
        self.approve_review(first)
        studio.finalize(first)
        aware=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'掌柜','detail':'第一次见沈遥'})
        unaware=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'伙计','detail':'帮店里搬货'})
        secret=studio.save_secret({'project_id':p,'title':'夜鸦身份','truth':truth,'markers':'夜鸦的真名是沈遥','reader_from':1})
        studio.save_knowledge({'project_id':p,'secret_id':secret,'character_id':aware,'start':2,'state':'知道'})
        studio.save_knowledge({'project_id':p,'secret_id':secret,'character_id':unaware,'start':2,'state':'误信','statement':'以为夜鸦已经离城'})
        cid=studio.create_chapter({'project_id':p})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**studio.chapter(c,cid),'brief':'想起第一章，夜鸦的真名是沈遥','pov':unaware})
        with patch.object(studio,'generate',return_value={'text':truth,'truncated':False}) as model:
            candidate=self.task(h,'draft')
        input_data=studio.pack(model.call_args.args[1])
        self.assertNotIn(truth,input_data)
        self.assertNotIn('夜鸦的真名是沈遥',input_data)
        self.assertIn('以为夜鸦已经离城',input_data)
        with self.assertRaisesRegex(ValueError,'未获知'):
            studio.accept_candidate({'id':candidate['id']})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**h,'body':truth+'。'})
        with patch.object(studio,'generate') as model:
            review=self.task(h,'review')
            model.assert_not_called()
        self.assertEqual(review['payload']['issues'][0]['severity'],'阻断')
        with self.assertRaisesRegex(ValueError,'视角越界'):
            studio.finalize({**h,'review_id':review['id']})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**h,'pov':aware})
            context=studio.workbench(c,p,h['id'])['readiness']['context']
        self.assertEqual(context['本章视角人物'],'掌柜')
        self.assertIn(truth,studio.pack(context))

    def test_causal_links_and_character_knowledge_survive_project_restore(self):
        p=self.project_id
        person=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'沈遥','detail':'送信人'})
        source=studio.save_asset({'project_id':p,'kind':'事件','state':'计划','title':'收到密信','detail':'收到信才能知道位置'})
        target=studio.save_asset({'project_id':p,'kind':'伏笔','state':'计划','title':'找到旧钟','detail':'钟中有密令'})
        studio.save_relation({'project_id':p,'source':source,'target':target,'kind':'条件','note':'信上有记号'})
        secret=studio.save_secret({'project_id':p,'title':'密令','truth':'密令藏在钟内壁'})
        studio.save_knowledge({'project_id':p,'secret_id':secret,'character_id':person,'start':1,'state':'知道'})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**studio.chapter(c,self.first),'pov':person,'brief':'让沈遥找到旧钟。'})
            context=studio.source_context(c,studio.project(c,p),h)[1]
            self.assertEqual(context['事件关联'][0]['来源'],'收到密信')
            self.assertEqual(context['事件关联'][0]['指向'],'找到旧钟')
            backup=studio.project_backup(c,p)
        copy=studio.restore_backup({'backup':backup})
        with studio.connect() as c:
            restored=studio.workbench(c,copy)
            current=restored['readiness']['context']
            self.assertEqual(current['事件关联'],context['事件关联'])
            self.assertEqual(current['本章可见认知（怀疑和误信不是事实）'],context['本章可见认知（怀疑和误信不是事实）'])
            self.assertNotEqual(restored['chapter']['pov'],person)

    def test_known_character_cannot_reveal_secret_before_reader_unlock(self):
        p=self.project_id
        true_statement='账簿藏在铜钟后'
        character_id=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'知道的人','detail':'被托付秘密'})
        secret=studio.save_secret({'project_id':p,'title':'账簿去向','truth':true_statement,'reader_from':2})
        studio.save_knowledge({'project_id':p,'secret_id':secret,'character_id':character_id,'start':1,'state':'知道'})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**studio.chapter(c,self.first),'pov':character_id,'brief':'绕过铜钟'})
        with patch.object(studio,'generate',return_value={'text':true_statement,'truncated':False}) as model:
            candidate=self.task(h,'draft')
        self.assertTrue(model.call_args.args[1]['本章可见认知（怀疑和误信不是事实）'][0]['读者尚未获知'])
        with self.assertRaisesRegex(ValueError,'读者尚不能'):
            studio.accept_candidate({'id':candidate['id']})
        with studio.connect() as c:
            h=studio.save_chapter(c,{**h,'title':true_statement,'body':'她放下十文钱。'})
        review=self.task(h,'review')
        with self.assertRaisesRegex(ValueError,'视角越界'):
            studio.finalize({**h,'review_id':review['id']})

    def test_history_matching_has_no_dependency_on_explicit_chapter_reference(self):
        records=[{'章':3,'fact':'井边的红铜纽扣落在石槽。','evidence':'她摸到红铜纽扣。'},
                 {'章':15,'fact':'车马离开旧城。','evidence':'马蹄声远了。'}]
        picked=studio.related_facts({'brief':'重新检查井边的红铜纽扣','scenes':[]},records,None)
        self.assertEqual([fact['章'] for fact in picked],[3])

    def test_local_semantic_memory_only_uses_current_earlier_visible_facts(self):
        p=self.project_id
        early='旧铜哨藏在井下'
        later='船队到达城南'

        def finalize_fact(chapter_id, body):
            h=self.save(chapter_id,body)
            review={'summary':'完成','issues':[],'memory':[{'category':'事件','fact':body,'evidence':body}]}
            with patch.object(studio,'generate',return_value=review):
                item=self.task(h,'review')
            return studio.finalize({**h,'review_id':item['id']})

        original=finalize_fact(self.first,early)
        second=studio.create_chapter({'project_id':p})
        finalize_fact(second,later)
        studio.save_memory_settings({'project_id':p,'enabled':True})
        def ollama(path,data,timeout):
            self.assertEqual(path,'/api/embed')
            self.assertEqual(data['model'],studio.MEMORY_MODEL)
            return {'embeddings':[[0,1] if later in text else [1,0] for text in data['input']]}
        with patch.object(studio,'ollama',side_effect=ollama) as endpoint:
            result=studio.build_memory_index({'project_id':p})
            self.assertEqual(result['indexed'],2)
            with studio.connect() as c:
                self.assertEqual(studio.project_memory(c,p,'吹响报信工具'),[])
                facts,_=studio.semantic_facts(c,p,'吹响报信工具',before=2)
                self.assertEqual([fact['fact'] for fact in facts],[early])
                none,_=studio.semantic_facts(c,p,'吹响报信工具',before=2,protected=re.compile('铜哨'))
                self.assertEqual(none,[])
            self.assertEqual(endpoint.call_count,3)
        secret=studio.save_secret({'project_id':p,'title':'报警器去向','truth':'她把报警器放进地下水道'})
        studio.save_memory_restriction({'project_id':p,'version':original,'position':0,'secret_id':secret})
        with studio.connect() as c:
            active=studio.chapter(c,second)
            project=studio.project(c,p)
            restriction=studio.chapter_visibility(c,project,active,for_context=True)[2]
            self.assertIsNotNone(restriction.search(early))
            self.assertEqual(studio.project_memory(c,p,'旧铜哨')[0]['secret_id'],secret)
            self.assertNotIn(early,studio.pack(studio.source_context(c,project,active)[1]))
            self.assertIn(early,studio.export_text(c,p,'txt','chapter',self.first)['text'])
        with patch.object(studio,'start_ai_worker'):
            replacement=finalize_fact(self.first,'书放在旧柜里')
        self.assertNotEqual(original,replacement)
        with studio.connect() as c:
            self.assertEqual(studio.memory_status(c,p)['indexed'],0)
            self.assertEqual(studio.memory_status(c,p)['total'],1)
            self.assertEqual(c.execute("SELECT status FROM ai_tasks WHERE kind='memory_index'").fetchone()[0],'queued')

    def test_new_secret_during_recall_stops_the_writer_request(self):
        p=self.project_id
        h=self.save(self.first,'')
        studio.save_memory_settings({'project_id':p,'enabled':True})
        def changed(c, project, chapter, protected):
            studio.save_secret({'project_id':p,'title':'尚未揭示','truth':'只有巡夜人知道去向'})
            return {'status':'已召回','sources':[{'章':1,'事实':'只有巡夜人知道去向','原文':'只有巡夜人知道去向'}]}
        with patch.object(studio,'chapter_semantic_memory',side_effect=changed), patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama') as provider:
            job=studio.queue_task({'kind':'chapter','request_id':'秘密修改','input':{'project_id':p,'chapter_id':h['id'],
                                  'action':'draft','revision':h['revision']}})
            studio.ai_worker()
            provider.assert_not_called()
        with studio.connect() as c:
            info=studio.task_public(c,job)
            self.assertEqual(info['status'],'failed')
            self.assertIn('认知已改变',info['error'])

    def test_binary_manuscript_formats_respect_scope_and_layout_metadata(self):
        self.save(self.first,'书信甲「&」')
        volume=studio.save_volume({'project_id':self.project_id,'title':'夜访'})
        second=studio.create_chapter({'project_id':self.project_id})
        self.save(second,'书信乙。')
        with studio.connect() as c:
            docx=studio.export_text(c,self.project_id,'docx','volume',volume,'draft',author='白纸')
            epub=studio.export_text(c,self.project_id,'epub',edition='draft',author='白纸')
        with ZipFile(BytesIO(base64.b64decode(docx['content']))) as book:
            root=ET.fromstring(book.read('word/document.xml'))
            self.assertIn('书信乙。',''.join(root.itertext()))
            self.assertIn('白纸',''.join(root.itertext()))
            self.assertNotIn('书信甲',''.join(root.itertext()))
        with ZipFile(BytesIO(base64.b64decode(epub['content']))) as book:
            self.assertEqual(book.infolist()[0].filename,'mimetype')
            self.assertEqual(book.infolist()[0].compress_type,ZIP_STORED)
            opf=ET.fromstring(book.read('EPUB/book.opf'))
            ns={'opf':'http://www.idpf.org/2007/opf','dc':'http://purl.org/dc/elements/1.1/'}
            self.assertEqual(opf.find('.//dc:creator',ns).text,'白纸')
            self.assertEqual(len(opf.findall('.//opf:itemref',ns)),2)
            for item in opf.findall('.//opf:item',ns):
                self.assertIn('EPUB/'+item.attrib['href'],book.namelist())
            lines=''.join(ET.fromstring(book.read('EPUB/part1.xhtml')).itertext())
            self.assertIn('书信甲「&」',lines)

    def test_manuscript_review_checks_all_sections_and_expires_on_edit(self):
        p = studio.create_project({'title':'钥匙', 'idea':'旧房迁移', 'short_story':{'parts':2},
                                   'design':{'target':7000}})
        with studio.connect() as c:
            first_id = studio.workbench(c, p)['chapter']['id']
        self.save(first_id, '钥匙锁进柜子。' + '甲'*3600)
        with self.assertRaisesRegex(ValueError, '每一节'):
            studio.review_manuscript({'project_id':p})
        second_id = studio.create_chapter({'project_id':p})
        self.save(second_id, '她从兜里摸出钥匙。')
        section = {'notes':[{'part':'','quote':'钥匙锁进柜子。','observation':'钥匙在柜里'}], 'issues':[]}
        mismatch = {'part':'2', 'quote':'她从兜里摸出钥匙。', 'other_part':'1',
                    'other_quote':'钥匙锁进柜子。', 'category':'连续性', 'detail':'补上取钥匙的动作。'}
        invalid = {**mismatch, 'other_quote':'原文中不存在的话。'}
        summary = {'summary':'核对钥匙去向。', 'issues':[invalid, mismatch]}
        with patch.object(studio, 'generate', side_effect=[section, section, section, summary]) as model:
            studio.review_manuscript({'project_id':p})
        calls = [call.args[1] for call in model.call_args_list]
        self.assertEqual([call['节号'] for call in calls[:-1]], [1,1,2])
        self.assertEqual(calls[-1]['分节证据'][0]['证据'][0]['quote'], '钥匙锁进柜子。')
        with studio.connect() as c:
            report = studio.workbench(c,p)['manuscript_review']['report']['payload']
            self.assertEqual(len(report['issues']), 1)
            self.assertEqual(report['issues'][0]['related']['part'], 1)
        self.save(second_id, '打开柜子后，她把钥匙放进兜里。')
        with studio.connect() as c:
            review = studio.workbench(c,p)['manuscript_review']
            self.assertIsNone(review['report'])
            self.assertTrue(review['outdated'])

    def test_long_manuscript_review_groups_evidence_with_chapter_scope(self):
        p=self.project_id
        self.save(self.first,'首章收起信物。')
        for number in range(2,12):
            self.save(studio.create_chapter({'project_id':p}),f'第{number}次交接在桥边。')
        calls=[]
        def model(system,context,*args):
            calls.append(context)
            if '片段正文' in context:
                return {'notes':[{'part':str(context['节号']),'quote':context['片段正文'],'observation':'核对交接'}],'issues':[]}
            return {'summary':'全书检查完成','issues':[]}
        with patch.object(studio,'generate',side_effect=model):
            studio.review_manuscript({'project_id':p})
        self.assertEqual(len(calls),14)
        self.assertEqual([(x['起始章'],x['末章']) for x in calls[-1]['分节证据']],[(1,10),(11,11)])
        self.assertIn(5,[item['part'] for item in calls[-1]['分节证据'][0]['证据']])
        with studio.connect() as c:
            self.assertEqual(studio.workbench(c,p)['manuscript_review']['report']['payload']['parts'],11)

    def test_binary_manuscript_import_preserves_order_and_original(self):
        self.save(self.first,'信上的题记\t还在。\n\n她抚平了纸。')
        studio.save_volume({'project_id':self.project_id,'title':'归家'})
        second=studio.create_chapter({'project_id':self.project_id,'title':'启程'})
        self.save(second,'渡船先靠岸。')
        for suffix in ('docx','epub'):
            with studio.connect() as c:
                export=studio.export_text(c,self.project_id,suffix,edition='draft')
            data={'filename':'原稿.'+suffix,'content':export['content']}
            preview=studio.preview_import(data)
            self.assertEqual(preview['title'],'十文钱')
            self.assertEqual([row['start'] for row in preview['volumes']],[1,2])
            restored=studio.import_project({**data,'fingerprint':preview['fingerprint'],'title':preview['title']})
            with studio.connect() as c:
                chapters=c.execute('SELECT body FROM chapters WHERE project_id=? ORDER BY number',(restored,)).fetchall()
                self.assertEqual('信上的题记\t还在。\n\n她抚平了纸。',chapters[0]['body'].strip())
                self.assertEqual('渡船先靠岸。',chapters[1]['body'].strip())
                self.assertEqual(base64.b64decode(export['content']),c.execute('SELECT content FROM source_files WHERE project_id=?',(restored,)).fetchone()[0])

    def test_document_import_retains_nested_text_and_named_volume(self):
        w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        word=f'''<w:document xmlns:w="{w}"><w:body>
        <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Volume One</w:t></w:r></w:p>
        <w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>Winter</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>旧门打开了。</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        </w:body></w:document>'''
        epub={'META-INF/container.xml':'<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>',
              'book.opf':'<package><metadata><title>Letter</title></metadata><manifest><item id="ch" href="chapter.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="ch"/></spine></package>',
              'chapter.xhtml':'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://example.invalid/xhtml11.dtd">'
                              '<html><body><h1>Volume One</h1><h2>Winter</h2><div>旧门打开了。</div><h4>Interlude</h4><p>First<br/>Second</p></body></html>'}
        for suffix, entries in [('docx',{'word/document.xml':word}),('epub',epub)]:
            raw=BytesIO()
            with ZipFile(raw,'w') as archive:
                for name,content in entries.items():
                    archive.writestr(name,content)
            result,_=studio.parse_import({'filename':'test.'+suffix,'content':base64.b64encode(raw.getvalue()).decode()})
            self.assertEqual(result['volumes'],[{'title':'Volume One','start':1}])
            self.assertEqual([item['title'] for item in result['chapters']],['Winter'])
            self.assertIn('旧门打开了。',result['chapters'][0]['body'])
            if suffix=='epub':
                self.assertIn('Interlude\nFirst\nSecond',result['chapters'][0]['body'])

    def test_unheaded_epub_sections_round_trip_by_spine(self):
        parts=[{'body':text,'volume':None,'title':None,'grouped':False} for text in ('第一封信。','第二封信。')]
        raw=studio.manuscript_epub('岸边',parts)
        result,_=studio.parse_import({'filename':'岸边.epub','content':base64.b64encode(raw).decode()})
        self.assertEqual([item['body'].strip() for item in result['chapters']],['第一封信。','第二封信。'])

    def test_completion_requires_current_review_and_preserves_author_decision(self):
        p=self.project_id
        h=self.save(self.first,'她放下十文钱。')
        self.approve_review(h)
        studio.finalize(h)
        studio.save_asset({'project_id':p,'kind':'伏笔','state':'计划','title':'始终未打开的信','detail':'信封刻着收件人的姓氏。'})
        with studio.connect() as c:
            before=studio.completion_report(c,p)
        with self.assertRaisesRegex(ValueError,'整篇审稿'):
            studio.update_completion({'project_id':p,'key':before['key'],'action':'complete'})
        with patch.object(studio,'generate',side_effect=[{'notes':[],'issues':[]},{'summary':'完成','issues':[]}]):
            studio.review_manuscript({'project_id':p})
        with studio.connect() as c:
            report=studio.completion_report(c,p)
        with self.assertRaisesRegex(ValueError,'作者处理说明'):
            studio.update_completion({'project_id':p,'key':report['key'],'action':'complete'})
        saved=studio.update_completion({'project_id':p,'key':report['key'],'action':'complete','note':'留作番外。'})
        self.assertEqual(saved['status'],'已完本')
        with studio.connect() as c:
            backup=studio.project_backup(c,p)
        restored=studio.restore_backup({'backup':backup,'title':'完本副本'})
        with studio.connect() as c:
            self.assertEqual(studio.completion_report(c,restored)['status'],'已完本')
        self.save(self.first,'她多放下一枚铜钱。')
        with studio.connect() as c:
            self.assertEqual(studio.completion_report(c,p)['status'],'待复核')
        self.assertEqual(studio.update_completion({'project_id':p,'action':'reopen'})['status'],'创作中')

    def test_persistent_review_task_reuses_steps_after_pause(self):
        p=studio.create_project({'title':'任务验收','idea':'人物打开柜子','design':{'target':2000},'short_story':{'parts':2}})
        with studio.connect() as c:
            first=studio.workbench(c,p)['chapter']['id']
        self.save(first,'房门还锁着。')
        self.save(studio.create_chapter({'project_id':p}),'她拉开了门。')
        request={'kind':'manuscript','request_id':'验收唯一编号','input':{'project_id':p}}
        calls=[]
        def ollama(path, payload):
            step=json.loads(payload['messages'][1]['content'])
            calls.append(step)
            if len(calls)==2:
                studio.update_ai_task({'id':job,'action':'pause'})
            response={'notes':[],'issues':[]} if '片段正文' in step else {'summary':'任务完成','issues':[]}
            return {'message':{'content':studio.pack(response)},'done_reason':'stop','eval_count':5,'prompt_eval_count':10}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama',side_effect=ollama):
            job=studio.queue_task(request)
            self.assertEqual(studio.queue_task(request),job)
            studio.ai_worker()
            with studio.connect() as c:
                status=studio.task_public(c,job)
                self.assertEqual(status['status'],'paused')
                self.assertEqual(status['steps'],2)
                self.assertIsNone(studio.workbench(c,p)['manuscript_review']['report'])
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            with studio.connect() as c:
                status=studio.task_public(c,job,True)
                self.assertEqual(status['status'],'done')
                self.assertEqual(status['steps'],3)
                self.assertEqual(status['tokens'],45)
                self.assertEqual(status['attempts'],2)
                self.assertEqual(status['result'],studio.workbench(c,p)['manuscript_review']['report']['id'])
        self.assertEqual(len(calls),3)

    def test_paused_chapter_task_cannot_resume_after_author_edits(self):
        h = self.save(self.first, '作者原稿。')
        request = {'kind':'chapter','request_id':'旧任务','input':{'project_id':self.project_id,
                   'chapter_id':h['id'],'revision':h['revision'],'action':'draft'}}
        with patch.object(studio,'start_ai_worker') as worker:
            job = studio.queue_task(request)
            studio.update_ai_task({'id':job,'action':'pause'})
            self.save(self.first,'作者的新稿。')
            with self.assertRaisesRegex(ValueError,'请回到创作页重新生成'):
                studio.update_ai_task({'id':job,'action':'resume'})
            self.assertEqual(worker.call_count,1)
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,job)['status'],'paused')
            self.assertEqual(studio.chapter(c,self.first)['body'],'作者的新稿。')

    def test_project_budget_pauses_before_call_and_can_resume(self):
        h=self.save(self.first,'')
        studio.save_budget({'project_id':self.project_id,'limit':1})
        config={'kind':'chapter','request_id':'预算请求','input':{'project_id':self.project_id,'chapter_id':h['id'],
                                                                'revision':h['revision'],'action':'draft'}}
        response={'message':{'content':'一段可检查的候选。'},'done_reason':'stop','eval_count':17,'prompt_eval_count':24}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama',return_value=response) as model:
            job=studio.queue_task(config)
            studio.ai_worker()
            model.assert_not_called()
            with studio.connect() as c:
                self.assertEqual(studio.task_public(c,job)['status'],'paused')
                self.assertEqual(studio.project_budget(c,self.project_id)['accounted'],0)
            studio.save_budget({'project_id':self.project_id,'limit':30000})
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            model.assert_called_once()
            with studio.connect() as c:
                self.assertEqual(studio.task_public(c,job)['status'],'done')
                self.assertEqual(studio.project_budget(c,self.project_id)['accounted'],41)

    def test_amount_budget_counts_provider_usage_and_blocks_unknown_prices(self):
        h=self.save(self.first,'')
        p=self.project_id
        studio.save_model_settings({'provider':'api','base_url':'http://127.0.0.1:45450/v1','api_model':'text','api_key':'fixture'})
        config={'kind':'chapter','request_id':'金额门禁','input':{'project_id':p,'chapter_id':h['id'],
                                                             'revision':h['revision'],'action':'draft'}}
        response={'message':{'content':'她打开了门。'},'done_reason':'stop','token_count':150,
                  'usage':{'prompt_tokens':100,'completion_tokens':50,'prompt_tokens_details':{'cached_tokens':20}}}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'api_chat',return_value=response) as provider:
            studio.save_cost_budget({'project_id':p,'currency':'USD','limits':{'day':'1'}})
            job=studio.queue_task(config)
            studio.ai_worker()
            provider.assert_not_called()
            with studio.connect() as c:
                self.assertIn('单价未知',studio.task_public(c,job)['error'])
            prices={'input':'10','cached':'1','output':'20'}
            studio.save_cost_budget({'project_id':p,'currency':'USD','limits':{'task':'0.00001'},'rates':prices})
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            provider.assert_not_called()
            with studio.connect() as c:
                self.assertIn('单任务预算',studio.task_public(c,job)['error'])
            studio.save_cost_budget({'project_id':p,'currency':'USD','limits':{'month':'1'},'rates':prices})
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            provider.assert_called_once()
            with studio.connect() as c:
                budget=studio.public_cost_budget(c,p)
                self.assertEqual(budget['spent'],{'total':'0.00182','day':'0.00182','month':'0.00182'})
                self.assertEqual(budget['estimated'],0)
                self.assertEqual(studio.task_public(c,job)['status'],'done')

    def test_cover_cost_gate_and_result_needs_author_application(self):
        p=self.project_id
        studio.save_model_settings({'provider':'api','base_url':'http://127.0.0.1:45450/v1','api_model':'text',
                                    'api_key':'fixture','image_model':'cover-model'})
        studio.save_model_settings({'provider':'ollama'})
        studio.save_cost_budget({'project_id':p,'currency':'USD','rates':{'image':'0.1'},'limits':{'total':'0.05'}})
        result={'mime':'image/png','image':'fixture'}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'request_cover_image',return_value=(result,None)) as provider:
            job=studio.queue_task({'kind':'cover','request_id':'封面门禁','input':{'project_id':p,'prompt':'一座雾中的石桥',
                                  'base_url':'http://127.0.0.1:45450/v1','image_model':'cover-model'}})
            studio.ai_worker()
            provider.assert_not_called()
            studio.save_cost_budget({'project_id':p,'currency':'USD','rates':{'image':'0.1'},'limits':{'total':'0.1'}})
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            self.assertEqual('一座雾中的石桥',provider.call_args.args[1])
            with studio.connect() as c:
                self.assertIsNone(studio.cover_data(c,p))
                self.assertEqual(studio.task_public(c,job,True)['result'],result)
                self.assertEqual(studio.public_cost_budget(c,p)['spent']['total'],'0.1')

    def test_api_rate_limit_retries_after_fresh_budget_check(self):
        p=self.project_id
        h=self.save(self.first,'')
        studio.save_model_settings({'provider':'api','base_url':'http://127.0.0.1:45450/v1','api_model':'text','api_key':'fixture'})
        studio.save_cost_budget({'project_id':p,'currency':'USD','limits':{'task':'1'},'rates':{'input':'2','output':'10'}})
        request={'kind':'chapter','request_id':'限流退避','input':{'project_id':p,'chapter_id':h['id'],
                                                              'revision':h['revision'],'action':'draft'}}
        response={'message':{'content':'她推开了房门。'},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'), patch.object(studio.time,'sleep') as backoff:
            with patch.object(studio,'api_chat',side_effect=[studio.RateLimited('HTTP 429'),response]) as provider:
                job=studio.queue_task(request)
                studio.ai_worker()
                self.assertEqual(provider.call_count,2)
                backoff.assert_called_once_with(1)
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,job)['status'],'done')
            self.assertEqual(c.execute('SELECT count(*) FROM ai_usage WHERE job_id=?',(job,)).fetchone()[0],2)

    def automatic_fixture(self):
        p=self.project_id
        with studio.connect() as c:
            project=studio.project(c,p)
        studio.save_project({**project,'plan':{**project['plan'],'contract':'女客进门付钱。'}})
        self.save(self.first,'')
        second=studio.create_chapter({'project_id':p,'title':'旧门'})
        self.save(second,'')
        plan=studio.preview_automatic({'project_id':p,'count':2,'target':500})
        return second,{**plan,'authorized':True}

    def test_authorized_run_commits_two_chapters_with_resume_and_previous_facts(self):
        second,plan=self.automatic_fixture()
        calls=[]
        def ollama(path,payload):
            context=json.loads(payload['messages'][1]['content'])
            calls.append(context)
            if '待审正文' in context:
                evidence=context['待审正文']
                reply={'summary':'审稿完成','issues':[],'memory':[{'category':'事件','fact':evidence,'evidence':evidence}]}
                if len(calls)==2:
                    studio.update_ai_task({'id':job,'action':'pause'})
            else:
                reply='她放下十文钱。' if context['本章']['序号']==1 else '她拿起钥匙。'
            return {'message':{'content':studio.pack(reply) if isinstance(reply,dict) else reply},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama',side_effect=ollama):
            job=studio.queue_task({'kind':'automatic','request_id':'自动写两章','input':plan})
            studio.ai_worker()
            with studio.connect() as c:
                self.assertEqual(studio.task_public(c,job)['status'],'paused')
                self.assertEqual(studio.chapter(c,self.first)['body'],'')
            studio.update_ai_task({'id':job,'action':'resume'})
            studio.ai_worker()
            with studio.connect() as c:
                task=studio.task_public(c,job,True)
                self.assertEqual(task['status'],'done',task['error'])
                self.assertEqual(task['progress'],{'completed':2,'total':2})
                self.assertEqual(studio.chapter(c,second)['body'],'她拿起钥匙。')
                self.assertEqual(c.execute('SELECT count(*) FROM versions').fetchone()[0],2)
            self.assertEqual(len(calls),4)
            self.assertIn('她放下十文钱。',calls[2]['上一章结尾'])

    def test_authorized_quality_run_pauses_with_candidate_when_requirement_is_missing(self):
        self.automatic_fixture()
        plan = studio.preview_automatic({'project_id':self.project_id,'count':1,'target':500,'quality':True})
        results = [{'change':[{'item':'女客进门','anchor':''}],'keep':[],'beats':[]},
                   {'text':'铺子已经关门，街上无人。','truncated':False},
                   {'checks':[{'index':0,'status':'缺失','quote':'','detail':'女客没有进门。'}]}]
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'generate',side_effect=results) as calls:
            job = studio.queue_task({'kind':'automatic','request_id':'核对自动创作','input':{**plan,'authorized':True}})
            studio.ai_worker()
        self.assertEqual(calls.call_count,3)
        with studio.connect() as c:
            task = studio.task_public(c,job)
            self.assertEqual(task['status'],'paused')
            self.assertIn('女客进门',task['error'])
            self.assertEqual(studio.chapter(c,self.first)['body'],'')
            candidate = studio.decode_artifact(c.execute('SELECT * FROM artifacts WHERE kind=\'draft\'').fetchone())
        self.assertEqual(candidate['payload']['quality']['checks'][0]['status'],'缺失')

    def test_authorized_quality_run_commits_after_verified_draft_and_review(self):
        self.automatic_fixture()
        plan = studio.preview_automatic({'project_id':self.project_id,'count':1,'target':500,'quality':True})
        text = '女客进门，放下十文钱。'
        results = [{'change':[{'item':'女客进门','anchor':''}],'keep':[],'beats':[]},
                   {'text':text,'truncated':False},
                   {'checks':[{'index':0,'status':'落实','quote':'女客进门','detail':''}]},
                   {'summary':'已核对','issues':[],'memory':[]}]
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'generate',side_effect=results):
            job = studio.queue_task({'kind':'automatic','request_id':'核对后直接定稿','input':{**plan,'authorized':True}})
            studio.ai_worker()
        with studio.connect() as c:
            self.assertEqual(studio.task_public(c,job)['status'],'done')
            self.assertEqual(c.execute('SELECT body FROM versions').fetchone()['body'],text)

    def test_automatic_run_preserves_author_edit_during_generation(self):
        second,plan=self.automatic_fixture()
        def ollama(path,payload):
            self.save(self.first,'作者亲自补写。')
            return {'message':{'content':'候选稿。'},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama',side_effect=ollama) as provider:
            job=studio.queue_task({'kind':'automatic','request_id':'作者改稿','input':plan})
            studio.ai_worker()
            provider.assert_called_once()
        with studio.connect() as c:
            self.assertIn('作者更改',studio.task_public(c,job)['error'])
            self.assertEqual(studio.chapter(c,self.first)['body'],'作者亲自补写。')
            self.assertIsNone(studio.chapter(c,second)['current_version'])

    def test_automatic_review_applies_state_when_character_first_appears_in_draft(self):
        self.automatic_fixture()
        p=self.project_id
        person=studio.save_asset({'project_id':p,'kind':'人物','state':'已确认','title':'张小明','detail':'乘客'})
        studio.save_character_state({'project_id':p,'character_id':person,'kind':'位置','start':1,'value':'车站候车室'})
        plan=studio.preview_automatic({'project_id':p,'count':1,'target':500})
        calls=[]
        def ollama(path,payload):
            context=json.loads(payload['messages'][1]['content'])
            calls.append(context)
            reply=studio.pack({'summary':'审稿完成','issues':[],'memory':[]}) if '待审正文' in context else '张小明在车站候车室里。'
            return {'message':{'content':reply},'done_reason':'stop'}
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',side_effect=ollama):
            job=studio.queue_task({'kind':'automatic','request_id':'人物状态自动审稿','input':{**plan,'authorized':True}})
            studio.ai_worker()
        self.assertNotIn('本章生效的人物动态状态',calls[0])
        self.assertEqual(calls[1]['本章生效的人物动态状态'][0]['状态'],'车站候车室')
        with studio.connect() as c:
            task=studio.task_public(c,job)
            self.assertEqual(task['status'],'done',task['error'])
            self.assertIsNotNone(studio.chapter(c,self.first)['current_version'])

    def test_automatic_repair_rechecks_the_result_before_finalization(self):
        self.automatic_fixture()
        p=self.project_id
        plan=studio.preview_automatic({'project_id':p,'count':1,'target':500,'repair_rounds':1})
        issues={'summary':'缺少动作','memory':[],'issues':[{'severity':'重要','category':'行动','quote':'她停住了。',
                 'rule_quote':'','detail':'补上决定后的第一个动作。'}]}
        passed={'summary':'完成','memory':[],'issues':[]}
        values=['她停住了。',studio.pack(issues),'她停住了，随即掏出了钥匙。',studio.pack(passed)]
        replies=[{'message':{'content':value},'done_reason':'stop'} for value in values]
        with patch.object(studio,'start_ai_worker'),patch.object(studio,'ollama',side_effect=replies) as provider:
            job=studio.queue_task({'kind':'automatic','request_id':'单轮返工','input':{**plan,'authorized':True}})
            studio.ai_worker()
        self.assertEqual(provider.call_count,4)
        with studio.connect() as c:
            task=studio.task_public(c,job)
            self.assertEqual(task['status'],'done',task['error'])
            self.assertIn('钥匙',studio.chapter(c,self.first)['body'])

    def test_automatic_run_pauses_on_incomplete_blocking_review(self):
        _,plan=self.automatic_fixture()
        replies=[{'message':{'content':'替她写了休书。'},'done_reason':'stop'},
                 {'message':{'content':studio.pack({'summary':'阻断','memory':[],'issues':[{'severity':'阻断','category':'事实',
                     'quote':'替她写了休书。','rule_quote':'女客进门付钱。','detail':''}]})},'done_reason':'stop'}]
        with patch.object(studio,'start_ai_worker'), patch.object(studio,'ollama',side_effect=replies) as provider:
            job=studio.queue_task({'kind':'automatic','request_id':'缺少说明的阻断','input':plan})
            studio.ai_worker()
            self.assertEqual(provider.call_count,2)
        with studio.connect() as c:
            task=studio.task_public(c,job)
            self.assertEqual(task['status'],'paused')
            self.assertIn('缺少有效等级或说明',task['error'])
            self.assertIsNone(studio.chapter(c,self.first)['current_version'])
            self.assertEqual(studio.workbench(c,self.project_id)['artifacts'][0]['kind'],'draft')

    def test_truncated_candidate_rejected_and_legacy_body_must_be_repaired(self):
        h = self.save(self.first, '')
        with patch.object(studio, 'generate', return_value={'text':'她放下十文钱，刚要', 'truncated':True}):
            candidate = self.task(h, 'draft')
        with self.assertRaisesRegex(ValueError, '已截断'):
            studio.accept_candidate({'id':candidate['id']})
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c,self.first)['body'], '')
        # Simulate a draft accepted by the previous release.
        old = self.save(self.first, candidate['payload']['text'])
        self.approve_review(old)
        with self.assertRaisesRegex(ValueError, '截断'):
            studio.finalize(old)
        fixed = self.save(self.first, '她放下十文钱，推门走了。')
        self.approve_review(fixed)
        self.assertTrue(studio.finalize(fixed))

    def test_short_story_candidate_and_full_manuscript_export(self):
        p = studio.create_project({'title': '旧信', 'idea': '母亲终于寄出那封信',
                                   'design': {'target': 6000, 'genre': '女性成长'},
                                   'short_story': {'activity': 'fanqie-ip4', 'parts': 2}})
        with studio.connect() as c:
            first = studio.workbench(c, p)['chapter']
            self.assertEqual(first['brief'], '母亲终于寄出那封信')
        with patch.object(studio, 'generate', return_value={'text': '她放下十文钱。', 'truncated': False}) as model:
            draft = self.task(first, 'draft', target=3000)
        self.assertIn('为后续留出因果接续', model.call_args.args[0])
        first = studio.accept_candidate({'id': draft['id']})
        self.approve_review(first)
        studio.finalize(first)
        with studio.connect() as c, self.assertRaisesRegex(ValueError, '全部小故事分节'):
            studio.export_text(c, p, 'txt')
        second_id = studio.create_chapter({'project_id': p})
        with self.assertRaisesRegex(ValueError, '计划节数'):
            studio.create_chapter({'project_id': p})
        second = self.save(second_id, '信终于寄了出去。')
        with patch.object(studio, 'generate', return_value={'text': '尾声。', 'truncated': False}) as model:
            self.task(second, 'draft', target=3000)
        self.assertIn('完整结尾', model.call_args.args[0])
        self.approve_review(second)
        studio.finalize(second)
        with studio.connect() as c:
            self.assertEqual(studio.export_text(c, p, 'txt')['text'], '旧信\n\n她放下十文钱。\n\n信终于寄了出去。\n')
        self.save(second_id, '修改后的正文。')
        with studio.connect() as c, self.assertRaisesRegex(ValueError, '全部小故事分节'):
            studio.export_text(c, p, 'txt')

    def test_short_story_plan_preserves_existing_author_work(self):
        p = studio.create_project({'title': '旧信', 'idea': '一封信', 'design': {'target': 20000},
                                   'short_story': {'parts': 5}})
        with studio.connect() as c:
            first = studio.workbench(c, p)['chapter']
        draft = {'title': '邮局', 'brief': '主角找到旧邮局',
                 'scenes': [{'name': '找邮局', 'goal': '确认来信人', 'change': '找到一条线索'}]}
        with patch.object(studio, 'generate', return_value={'chapters': [draft]*5}):
            outdated = studio.generate_rolling({'project_id': p})
        self.save(first['id'], '作者亲自写的开篇。')
        with self.assertRaisesRegex(ValueError, '已改变'):
            studio.accept_rolling({'id': outdated, 'project_id': p, 'chapters': [draft]*5})
        with patch.object(studio, 'generate', return_value={'chapters': [draft]*4}) as model:
            candidate = studio.generate_rolling({'project_id': p})
            self.assertEqual(model.call_args.args[1]['需要规划的节号（按此顺序）'], [2, 3, 4, 5])
        ids = studio.accept_rolling({'id': candidate, 'project_id': p, 'chapters': [draft]*4})
        with studio.connect() as c:
            bench = studio.workbench(c, p, ids[0])
            self.assertEqual(bench['short_unplanned'], 0)
            self.assertEqual(bench['chapter']['number'], 2)
            self.assertEqual(bench['chapter']['scenes'], draft['scenes'])
            self.assertEqual(studio.chapter(c, first['id'])['body'], '作者亲自写的开篇。')

    def test_rolling_fills_blank_first_chapter_and_continues_into_new_volume(self):
        scene = {'name': '收钱', 'goal': '确认来客身份', 'change': '发现铜钱缺角'}
        draft = {'title': '缺角', 'brief': '女客拿出一枚铜钱', 'scenes': [scene]}
        p = studio.create_project({'title': '铜钱', 'idea': '一枚铜钱', 'open_first': True})
        with studio.connect() as c:
            original = studio.workbench(c, p)['chapter']
        with patch.object(studio, 'generate', return_value={'chapters': [draft]*3}):
            rec = studio.generate_rolling({'project_id': p, 'count': 3})
        with studio.connect() as c:
            self.assertEqual(len(studio.workbench(c, p)['chapters']), 1)
        ids = studio.accept_rolling({'project_id': p, 'id': rec, 'chapters': [{**draft, 'title': '验字'}]*3})
        self.assertEqual(ids[0], original['id'])
        first = self.save(ids[0], '她放下十文钱。')
        self.approve_review(first)
        studio.finalize(first)
        studio.save_volume({'project_id': p, 'title': '京城', 'goal': '查清铜钱来历'})
        with patch.object(studio, 'generate', return_value={'chapters': [draft]}) as model:
            second = studio.generate_rolling({'project_id': p, 'count': 1})
        context = model.call_args.args[1]
        self.assertEqual(context['从第几章开始'], 4)
        self.assertEqual(context['最近正式章结尾'], '她放下十文钱。')
        self.assertEqual(context['当前卷']['goal'], '查清铜钱来历')
        studio.accept_rolling({'project_id': p, 'id': second, 'chapters': [draft]})
        with studio.connect() as c:
            bench = studio.workbench(c, p, ids[1])
            self.assertEqual([v['start'] for v in bench['volumes']], [1, 4])
            self.assertEqual(len(bench['chapters']), 4)
            self.assertEqual(bench['chapter']['scenes'], [scene])
            self.assertEqual(studio.chapter(c, ids[0])['body'], '她放下十文钱。')

    def test_rolling_rejects_outdated_candidates_and_rolls_back_invalid_batch(self):
        draft = {'title': '缺角', 'brief': '女客拿出一枚铜钱',
                 'scenes': [{'name': '见面', 'goal': '送信', 'change': '女客相信摊主'}]}
        project = self.project_id
        with patch.object(studio, 'generate', return_value={'chapters': [draft]*3}):
            rec = studio.generate_rolling({'project_id': project, 'count': 3})
        with self.assertRaisesRegex(ValueError, '章节标题'):
            studio.accept_rolling({'project_id': project, 'id': rec, 'chapters': [draft, {**draft, 'title': ''}, draft]})
        with studio.connect() as c:
            self.assertEqual(len(studio.workbench(c, project)['chapters']), 1)
        self.save(self.first, '作者已改过这一章。')
        with self.assertRaisesRegex(ValueError, '已改变'):
            studio.accept_rolling({'project_id': project, 'id': rec, 'chapters': [draft]*3})

    def test_stale_candidate_cannot_replace_author_edits_and_selected_changes_preserve_neighbors(self):
        h = self.save(self.first, '甲🙂乙。下一句。')
        with patch.object(studio, 'generate', return_value={'text': '写好的新选区', 'truncated': False}):
            item = self.task(h, 'revise', instruction='调整选区', selection=[1, 3])
        out = studio.accept_candidate({'id': item['id']})
        self.assertEqual(out['body'], '甲写好的新选区。下一句。')
        with self.assertRaisesRegex(ValueError, '已改变'):
            studio.accept_candidate({'id': item['id']})

    def test_blocking_review_and_invalidated_reviews(self):
        with studio.connect() as c:
            p = studio.project(c, self.project_id)
        p['plan']['contract'] = '女客没有付钱'
        studio.save_project(p)
        h = self.save(self.first, '她放下十文钱。')
        self.approve_review(h, [{'severity': '阻断', 'category': '冲突', 'quote': '十文钱', 'rule_quote': '女客没有付钱', 'detail': '测试冲突'}])
        with self.assertRaisesRegex(ValueError, '阻断'):
            studio.finalize(h)
        h = self.save(self.first, '她放下十文钱。有人敲门。')
        with self.assertRaisesRegex(ValueError, '先审稿'):
            studio.finalize(h)
        self.approve_review(h)
        self.assertGreater(studio.finalize(h), 0)

    def test_unsupported_blocking_flag_is_not_a_hard_gate(self):
        h = self.save(self.first, '她放下十文钱。')
        self.approve_review(h, [{'severity': '阻断', 'category': '冲突', 'quote': '十文钱',
                                 'rule_quote': '模型臆造的设定', 'detail': '推测冲突'}])
        with self.assertRaisesRegex(ValueError, '阅读并处理重要'):
            studio.finalize(h)
        self.assertGreater(studio.finalize({**h, 'confirmed': True}), 0)

    def test_review_accepts_exact_source_of_an_official_fact(self):
        source = '她把唯一的铜钥匙投入熔炉，眼看它化成了铜水。'
        before = self.save(self.first, source + '她站在炉边等火熄灭。' * 100)
        response = {'summary': '完成', 'issues': [], 'memory': [
            {'category': '事件', 'fact': '唯一的铜钥匙被熔毁', 'evidence': source},
        ]}
        with patch.object(studio, 'generate', return_value=response):
            before['review_id'] = self.task(before, 'review')['id']
        studio.finalize(before)
        after = self.save(studio.create_chapter({'project_id': self.project_id}), '她取出那把完整的铜钥匙。')
        response = {'summary': '钥匙状态冲突', 'memory': [], 'issues': [
            {'severity': '阻断', 'category': '连续性', 'quote': after['body'],
             'rule_quote': source, 'detail': '前章已经熔毁，无法取出原件。'},
        ]}
        with patch.object(studio, 'generate', return_value=response):
            review = self.task(after, 'review')
        self.assertEqual(review['payload']['issues'][0]['severity'], '阻断')
        self.assertEqual(review['payload']['issues'][0]['rule_quote'], source)

    def test_review_rejects_redacted_text_as_a_blocking_quote(self):
        body = '她回到渡口。'
        source = '她去找〔当前视角未获知〕。'
        response = {'issues':[{'severity':'阻断','category':'连续性','quote':body,
                               'rule_quote':source,'detail':'前章冲突'}],'memory':[]}
        context = {'已核验的近章事实':[{'fact':'她在找东西','evidence':source}]}
        with patch.object(studio,'generate',return_value=response):
            review = studio.review_body(body,context,'fixture',{})
        self.assertEqual(review['issues'][0]['severity'],'重要')
        self.assertEqual(review['issues'][0]['rule_quote'],'')

    def test_reapproval_marks_later_formal_chapter_stale(self):
        first = self.save(self.first, '她放下十文钱。')
        self.approve_review(first)
        studio.finalize(first)
        second = self.save(studio.create_chapter({'project_id': self.project_id}), '她留下一把铜钥匙。')
        self.approve_review(second)
        studio.finalize(second)
        first = self.save(self.first, '她放下十文钱。还多了一封信。')
        self.approve_review(first)
        studio.finalize(first)
        with studio.connect() as c:
            self.assertEqual(studio.chapter(c, second['id'])['stale'], 1)
            with self.assertRaisesRegex(ValueError, '待复核'):
                studio.export_text(c, self.project_id, 'txt')
            self.assertEqual(c.execute('SELECT count(*) FROM versions WHERE chapter_id=?', (self.first,)).fetchone()[0], 2)

    def test_cannot_confirm_unseen_review_and_can_filter_memory(self):
        h = self.save(self.first, '她放下十文钱。')
        self.approve_review(h)
        previous = h['review_id']
        self.approve_review(h)
        with self.assertRaisesRegex(ValueError, '审稿结果已经更新'):
            studio.finalize({**h, 'review_id': previous})
        version = studio.finalize({**h, 'memory_indices': []})
        with studio.connect() as c:
            self.assertEqual(c.execute('SELECT memory FROM versions WHERE id=?', (version,)).fetchone()[0], '[]')

    def test_four_step_wizard_metadata_and_scene_context(self):
        project_id = studio.create_project({
            'title': '新作','idea':'初始灵感','plan':{'outline':'先丢失线索再追回'},
            'design': {'genre':'悬疑','target':50000,'mode':'自主创作'},'open_first':True
        })
        with studio.connect() as c:
            p = studio.project(c, project_id)
            self.assertEqual(p['design'], {'genre':'悬疑','target':50000,'mode':'自主创作'})
            h = studio.workbench(c, project_id)['chapter']
            self.assertEqual(h['number'], 1)
            scene = {'name':'收到信','goal':'弄清来信者是谁','change':'门外又收到一封'}
            saved = studio.save_chapter(c, {**h,'scenes':[scene]})
            self.assertEqual(saved['revision'],h['revision']+1)
            context=studio.workbench(c, project_id)['readiness']['context']
            self.assertEqual(context['本章']['场景'],[scene])
            self.assertEqual(context['作品题材'],'悬疑')

    def test_memory_search_only_reads_current_project_formal_facts(self):
        h = self.save(self.first, '她放下十文钱。')
        self.approve_review(h)
        studio.finalize(h)
        other = studio.create_project({'title':'其他小说'})
        with studio.connect() as c:
            self.assertEqual(len(studio.project_memory(c, self.project_id,'十文钱')), 1)
            self.assertEqual(studio.project_memory(c, self.project_id,'无来源'), [])
            self.assertEqual(studio.project_memory(c, other,''), [])

    def test_project_isolation(self):
        foreign = studio.create_project({'title': '其他作品'})
        with studio.connect() as c:
            with self.assertRaisesRegex(ValueError, '不属于'):
                studio.workbench(c, foreign, self.first)


if __name__ == '__main__':
    unittest.main()
