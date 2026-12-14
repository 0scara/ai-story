import copy
import json
import unittest
from unittest.mock import patch

import lab_quality as q
import lab_pipeline as p
import lab_runtime as runtime
import novel_lab as n
import test_pipeline as fixtures
Fake = fixtures.Fake


METHOD = {'name':'细节省略','purpose':'引导揣摩动机','steps':['设置悬念'],
          'conditions':['读者能推断缺失信息'],'pitfalls':['避免重要依据缺失']}


class Contracts(unittest.TestCase):
    def test_invalid_steps_and_json(self):
        for step in (1.0, ', ', '1.', '待补充', '   '):
            with self.subTest(step=step), self.assertRaisesRegex(ValueError,r'steps\[0\]'):
                q.validate({'methods':[dict(METHOD,steps=[step])]},q.BENCH)
        for raw in ('{"x":1,"x":2}', '{"x":NaN}'):
            with self.assertRaises(ValueError):
                q.decode(raw)

    def test_candidate_boundaries(self):
        chapter='\n第２章 返程\r\n'
        sep='\n＊＊＊\n'
        txt='楔子\n'+'往事。\n'*80+sep+'他出门。\n'*150+chapter+'他回家。\n'*600
        spans=p.spans(n,txt,900)
        self.assertEqual(spans[0][1],txt.index(sep)+1)
        self.assertEqual(spans[-1][1],len(txt))
        self.assertTrue(all(b-a<=900 for a,b,_ in spans))
        self.assertTrue(all(x[1]<=y[0] for x,y in zip(spans,spans[1:])))

    def test_source_ids(self):
        for ids in ([True,2],[1,1],[1,3]):
            with self.assertRaises(ValueError):
                q.validate({'methods':[dict(METHOD,source_ids=ids)]},q.GROUP,source_ids={1,2})


class Resume(unittest.TestCase):
    setUp = fixtures.PipelineTests.setUp
    tearDown = fixtures.PipelineTests.tearDown

    def test_pause_reopen_and_resume_ordered_benchmark(self):
        original=p.unload
        def stop_after_first(*args):
            original(*args)
            n.STOP.set()
        cfg=dict(self.cfg,models=list(runtime.DEFAULT_MODELS))
        with patch.object(p,'unload',side_effect=stop_after_first):
            j=n.start('benchmark',cfg)
            n.WORKER.join()
        self.assertEqual(n.stats()['jobs'][0]['status'],'paused')
        self.assertEqual(len(p.bench_rows(n,j)),1)
        with n.connect() as c:
            c.execute("UPDATE jobs SET status='running' WHERE id=?",(j,))
        n.init()
        n.start(None,None,j)
        n.WORKER.join()
        self.assertEqual(n.stats()['jobs'][0]['status'],'completed')
        self.assertEqual([d['model'] for path,d in Fake.calls if path=='/api/chat'],cfg['models'])
        self.assertEqual([d['model'] for d in p.bench_rows(n,j)],cfg['models'])

    def test_compatible_api_repairs_once(self):
        bad=copy.deepcopy(METHOD)
        bad['steps']=[', ']
        outputs=[bad,METHOD]
        def backend(_n,url,body):
            self.assertTrue(url.endswith('/chat/completions'))
            return {'choices':[{'message':{'content':json.dumps({'methods':[outputs.pop(0)]})}}],
                    'usage':{'completion_tokens':20}}
        with patch.object(p,'request',side_effect=backend):
            obj, metrics=p.checked_chat(n,dict(self.cfg,provider='openai'),'test',p.BENCH,q.BENCH)
        self.assertEqual(obj,{'methods':[METHOD]})
        self.assertEqual(metrics['attempts'],2)
        self.assertEqual(metrics['tokens'],20)
        self.assertIsNone(metrics['tokens_per_second'])
