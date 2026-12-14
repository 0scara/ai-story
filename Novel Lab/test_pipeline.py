import tempfile,unittest,pathlib,json,threading,hashlib
from http.server import HTTPServer,BaseHTTPRequestHandler
import novel_lab as n,lab_pipeline as p
class Fake(BaseHTTPRequestHandler):
    calls=[]; fail=False
    def log_message(self,*a):pass
    def do_GET(self):
        self.send_json({'models':[{'name':'fast','size':100},{'name':'main','size':200}]})
    def send_json(self,d):
        b=json.dumps(d).encode();self.send_response(200);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
    def do_POST(self):
        d=json.loads(self.rfile.read(int(self.headers['Content-Length'])));Fake.calls.append((self.path,d))
        if self.path=='/api/generate':return self.send_json({})
        prompt=d['messages'][-1]['content']; m={'name':'选择与代价','purpose':'人物动机','steps':['交代利益','做出选择'],'conditions':['存在冲突'],'pitfalls':['过度解释'],'evidence':'目标与压力冲突'}
        if '初步分类' in prompt:obj=dict.fromkeys(('genre','subgenre','market','mode','voice','pov','scene'),'都市');obj['limitations']=[]
        elif '候选知识：' in prompt:
            ids=[x['id'] for x in json.loads(prompt.split('候选知识：')[1].split('</候选知识>')[0])];method=dict(m,source_ids=ids);del method['evidence']
            if '深度复核' in prompt:method['review']='对照样本判断其适用边界'
            obj={'methods':[method]}
        elif Fake.fail and '研究目标' in prompt:obj={'methods':[]}
        elif '原创测试片段' in prompt:
            obj={'methods':[{k:v for k,v in m.items() if k!='evidence'}]}
        else:obj={'methods':[m],'style':{'voice':'口语','pov':'第三人称'},'scene':{'setting':'家中','conflict':'左右为难','boundary':'证据有限'},'limitations':[]}
        self.send_json({'message':{'content':json.dumps(obj,ensure_ascii=False)},'eval_count':100,'eval_duration':2000000000,'load_duration':1000000000})
class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();r=pathlib.Path(self.tmp.name);n.DATA=r/'data';n.EXPORT=r/'exports';n.DB=n.DATA/'lab.sqlite';self.src=r/'source';self.src.mkdir();n.init();Fake.calls=[];Fake.fail=False
        self.srv=HTTPServer(('127.0.0.1',0),Fake);threading.Thread(target=self.srv.serve_forever,daemon=True).start();self.cfg={'provider':'ollama','url':f'http://127.0.0.1:{self.srv.server_port}','model':'main','fast_model':'fast','sample_chars':1000,'limit':10}
        self.txt='第一章 开始\n'+''.join(f'第{i}天他回家看见桌上有一封信。母亲说饭凉了。\n' for i in range(1000))+'第二章 结局\n'+''.join(f'第{i}天他想起那封信。\n' for i in range(1000));self.a=self.src/'都市言情_甲.txt';self.a.write_text(self.txt);(self.src/'复制.txt').write_text(self.txt);(self.src/'空.txt').write_text('');(self.src/'未知权限.txt').write_text(self.txt+'附录');n.start('scan',{'root':str(self.src)});n.WORKER.join()
        with n.connect() as c:c.execute("UPDATE files SET rights='allowed',rights_note='原创测试' WHERE path NOT LIKE '%未知权限%' AND chinese>=1000")
    def tearDown(self):self.srv.shutdown();self.srv.server_close();self.tmp.cleanup()
    def test_upgrade_and_selection(self):
        with n.connect() as c: before=c.execute('SELECT count(*) FROM files').fetchone()[0]
        n.init();self.assertEqual(n.stats()['files'],before);self.assertEqual(len(p.select(n,self.cfg)),1);self.assertEqual(len(p.models(n,self.cfg)),2);self.assertEqual(len(p.spans(n,self.txt,1000)),4)
    def test_pipeline_retry_review_export(self):
        ids=p.select(n,self.cfg);cfg=dict(self.cfg,ids=ids);Fake.fail=True;j=n.start('pipeline',cfg);n.WORKER.join();self.assertEqual(n.stats()['jobs'][0]['status'],'partial');self.assertEqual(n.stats()['knowledge'],0)
        Fake.fail=False;n.start(None,None,j);n.WORKER.join();self.assertEqual(n.stats()['jobs'][0]['status'],'completed');rs=p.results(n);self.assertEqual(len(rs),4);self.assertEqual(len(p.select(n,self.cfg)),0);self.assertEqual(self.a.read_text(),self.txt)
        self.assertEqual(len([x for _,x in Fake.calls if 'messages' in x and '初步分类' in x['messages'][-1]['content']]),1)
        for k in rs[:2]:p.review(n,{'id':k['id'],'status':'approved'})
        e=pathlib.Path(p.export_approved(n));self.assertEqual(len(e.read_text().splitlines()),2)
        n.start('consolidate',dict(self.cfg,ids=[k['id'] for k in rs[:2]]));n.WORKER.join();self.assertEqual(n.stats()['jobs'][0]['status'],'completed')
        with n.connect() as c:c.execute("UPDATE files SET rights='denied' WHERE id=?",(ids[0],))
        self.assertEqual(len(p.results(n)),0);self.assertEqual(pathlib.Path(p.export_approved(n)).read_text(),'')
    def test_bench(self):
        n.start('benchmark',dict(self.cfg,models=['fast','main']));n.WORKER.join();self.assertEqual(n.stats()['jobs'][0]['status'],'completed')
        with n.connect() as c:
            r=c.execute('SELECT payload FROM lab_bench').fetchall();self.assertEqual(len(r),2);self.assertEqual(json.loads(r[0][0])['tokens_per_second'],50)
if __name__=='__main__':unittest.main()
