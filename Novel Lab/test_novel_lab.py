import tempfile, unittest, pathlib, sqlite3, threading, json
from http.server import BaseHTTPRequestHandler, HTTPServer
import novel_lab as n
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=pathlib.Path(self.tmp.name); n.DATA=self.root/'data'; n.EXPORT=self.root/'exports'; n.DB=n.DATA/'lab.sqlite'; self.src=self.root/'source'; self.src.mkdir(); n.init()
    def tearDown(self): self.tmp.cleanup()
    def test_scan(self):
        a=self.src/'玄幻_书.txt'; b=self.src/'玄幻_书全集.txt'; c=self.src/'经济学课程.txt'; a.write_text('第一章 开始\n林深回家。\n第二章 再见\n他走了。'); b.write_text(a.read_text().replace('\n','\n\n')); c.write_bytes('经济学课程\n第一课'.encode('gb18030')); orig=a.read_bytes()
        n.start('scan',{'root':str(self.src)}); n.WORKER.join(); s=n.stats(); self.assertEqual(s['files'],3); self.assertEqual(s['duplicates'],1); self.assertEqual(s['nonfic'],1); self.assertEqual(s['chapters'],4); self.assertEqual(a.read_bytes(),orig)
        self.assertTrue(pathlib.Path(n.export_data('report')).exists())
        b.unlink(); n.start('scan',{'root':str(self.src)}); n.WORKER.join(); self.assertEqual(n.stats()['files'],2)
    def test_resume(self):
        with n.connect() as c: j=c.execute("INSERT INTO jobs(kind,status,config) VALUES('scan','paused',?)",(json.dumps({'root':str(self.src)}),)).lastrowid
        n.start(None,None,j); n.WORKER.join(); self.assertEqual(n.stats()['jobs'][0]['status'],'completed')
    def test_research(self):
        (self.src/'书.txt').write_text('第一章\n他回家。'); n.start('scan',{'root':str(self.src)}); n.WORKER.join()
        with n.connect() as c: fid=c.execute('SELECT id FROM files').fetchone()[0]
        class Fake(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length'])); out=json.dumps({'message':{'content':json.dumps({'methods':[{'name':'场景行动','purpose':'呈现人物选择','steps':['设定目标'],'conditions':['需要明确动机'],'pitfalls':['避免解释过多'],'evidence':'行动呼应目标'}],'style':{'voice':'简洁','pov':'第三人称'},'scene':{'setting':'家中','conflict':'未知','boundary':'局部片段'},'limitations':[]})}}).encode(); self.send_response(200); self.end_headers(); self.wfile.write(out)
            def log_message(self,*a): pass
        srv=HTTPServer(('127.0.0.1',0),Fake); t=threading.Thread(target=srv.serve_forever,daemon=True); t.start()
        try:
            cfg={'ids':[fid],'model':'test','url':f'http://127.0.0.1:{srv.server_port}','provider':'ollama'}; n.start('research',cfg); n.WORKER.join(); self.assertEqual(n.stats()['knowledge'],0)
            with n.connect() as c: c.execute("UPDATE files SET rights='allowed',rights_note='原创测试' WHERE id=?",(fid,))
            n.start('research',cfg); n.WORKER.join(); self.assertEqual(n.stats()['knowledge'],1); n.start('research',cfg); n.WORKER.join(); self.assertEqual(n.stats()['knowledge'],1); self.assertIn('pending',pathlib.Path(n.export_data('knowledge')).read_text())
        finally: srv.shutdown(); srv.server_close()
    def test_url(self):
        with self.assertRaises(ValueError): n.validate_local('https://example.com')
if __name__=='__main__': unittest.main()
