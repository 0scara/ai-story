"""Model-call telemetry and optional local text traces."""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo


SCHEMA = """
CREATE TABLE IF NOT EXISTS model_trace_settings(
 project_id INTEGER PRIMARY KEY REFERENCES projects(id), days INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS model_calls(
 id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES ai_tasks(id),
 usage_id INTEGER UNIQUE REFERENCES ai_usage(id), provider TEXT NOT NULL,
 destination TEXT NOT NULL, model TEXT NOT NULL, category TEXT NOT NULL,
 started TEXT NOT NULL, took_ms INTEGER, queue_ms INTEGER, status TEXT NOT NULL,
 input_tokens INTEGER, cached_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER,
 error TEXT, input_text TEXT, output_text TEXT, expires TEXT);
CREATE INDEX IF NOT EXISTS model_calls_started ON model_calls(started);
CREATE INDEX IF NOT EXISTS model_calls_job ON model_calls(job_id);
"""


def now():
    return datetime.now(timezone.utc)


def purge(c):
    c.execute('UPDATE model_calls SET input_text=NULL,output_text=NULL,expires=NULL WHERE expires<=?', (now().isoformat(),))


def trace_settings(c, pid):
    row = c.execute('SELECT days FROM model_trace_settings WHERE project_id=?',(pid,)).fetchone()
    return {'days':row['days'] if row else 0}


def set_trace(c, pid, days, clear):
    if type(days) is not int or (days and not 1<=days<=90) or type(clear) is not bool:
        raise ValueError('保留期限须在 1 至 90 天之间，0 表示关闭。')
    if clear:
        c.execute('''UPDATE model_calls SET input_text=NULL,output_text=NULL,expires=NULL
                     WHERE job_id IN (SELECT id FROM ai_tasks WHERE project_id=?)''',(pid,))
    else:
        c.execute('INSERT OR REPLACE INTO model_trace_settings VALUES(?,?)',(pid,days))
    return trace_settings(c,pid)


def scrub(text, selected_secret):
    if selected_secret:
        text = text.replace(selected_secret,'〔已隐藏密钥〕')
    return re.sub(r'(?i)(?:(?:authorization\s*[:=]\s*)?bearer\s+)[\w.+/_=-]+|\bsk-[\w-]{8,}',
                  '〔已隐藏凭据〕',text)


def start(c, *, job, usage_id, provider, destination, model, category, messages, secret):
    pid = job['project_id'] if job else None
    days = trace_settings(c,pid)['days'] if pid is not None and messages else 0
    started = now()
    expires = (started+timedelta(days=days)).isoformat() if days else None
    input_text = scrub(json.dumps(messages,ensure_ascii=False),secret) if days else None
    return c.execute('''INSERT INTO model_calls(job_id,usage_id,provider,destination,model,category,started,queue_ms,status,input_text,expires)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
        (job['id'] if job else None,usage_id,provider,destination,model,category,started.isoformat(),
         job.get('monitor_queue_ms') if job else None,'running',input_text,expires)).lastrowid


def count(value):
    return value if type(value) is int and value>=0 else None


def finish(c, id, *, took_ms, status, usage=None, output=None, secret='', error=None):
    values = usage or {}
    text = scrub(output,secret) if isinstance(output,str) else None
    c.execute('''UPDATE model_calls SET took_ms=?,status=?,input_tokens=?,cached_tokens=?,output_tokens=?,total_tokens=?,
                 error=?,output_text=CASE WHEN input_text IS NOT NULL AND expires>? THEN ? ELSE NULL END WHERE id=?''',
              (took_ms,status,count(values.get('input')),count(values.get('cached')),count(values.get('output')),
               count(values.get('total')),error,now().isoformat(),text,id))


ROWS = """WITH calls AS (
 SELECT 'call-'||m.id AS key,m.job_id,m.model,m.provider,m.destination,m.category,
   monitor_day(m.started) AS day,m.started,monitor_clock(m.started) AS clock,julianday(m.started) AS sort_time,
   m.status,m.took_ms,m.queue_ms,m.input_tokens,m.cached_tokens,m.output_tokens,
   m.total_tokens,CASE WHEN m.category='text' THEN u.estimated END AS reserved,
   CASE WHEN t.kind='chapter' THEN coalesce(json_extract(t.input,'$.action'),'chapter') ELSE coalesce(t.kind,m.category) END AS kind,
   t.project_id,p.title,t.status AS task_status,
   a.currency,a.amount,a.reserved AS reserved_cost
 FROM model_calls m LEFT JOIN ai_usage u ON u.id=m.usage_id
 LEFT JOIN ai_tasks t ON t.id=m.job_id LEFT JOIN projects p ON p.id=t.project_id
 LEFT JOIN ai_costs a ON a.usage_id=u.id
 UNION ALL
 SELECT 'old-'||u.id,u.job_id,t.model,'历史','',CASE WHEN t.kind='cover' THEN 'image' ELSE 'text' END,
   substr(u.created,1,10),u.created,substr(u.created,12,8),monitor_old_time(u.created),'历史',NULL,NULL,a.input_tokens,a.cached_tokens,a.output_tokens,u.tokens,
   CASE WHEN t.kind<>'cover' THEN u.estimated END,
   CASE WHEN t.kind='chapter' THEN coalesce(json_extract(t.input,'$.action'),'chapter') ELSE t.kind END,
   t.project_id,p.title,t.status,a.currency,a.amount,a.reserved
 FROM ai_usage u JOIN ai_tasks t ON t.id=u.job_id LEFT JOIN projects p ON p.id=t.project_id
 LEFT JOIN ai_costs a ON a.usage_id=u.id LEFT JOIN model_calls m ON m.usage_id=u.id WHERE m.id IS NULL
), visible AS (
 SELECT * FROM calls WHERE project_id IS NULL OR project_id NOT IN (SELECT project_id FROM trashed_projects)
)"""


def timezone_for(value):
    try:
        return ZoneInfo(value)
    except (KeyError,ValueError):
        return datetime.now().astimezone().tzinfo


def prepare(c, tz):
    zone = timezone_for(tz)
    c.create_function('monitor_day',1,lambda value: datetime.fromisoformat(value).astimezone(zone).date().isoformat())
    c.create_function('monitor_clock',1,lambda value: datetime.fromisoformat(value).astimezone(zone).strftime('%H:%M:%S'))
    c.create_function('monitor_old_time',1,lambda value: datetime.fromisoformat(value).timestamp()/86400+2440587.5)
    return now().astimezone(zone).date()


SUMMARY = """count(*) AS calls,count(DISTINCT job_id) AS tasks,
 sum(total_tokens) AS tokens,sum(CASE WHEN total_tokens IS NULL THEN reserved END) AS reserved,
 count(*)-count(total_tokens) AS unknown,count(CASE WHEN status='failed' THEN 1 END) AS failed,
 count(CASE WHEN category='image' AND status IN ('received','历史') THEN 1 END) AS images,
 count(CASE WHEN category='embedding' THEN 1 END) AS embeddings,
 sum(input_tokens) AS input_tokens,sum(output_tokens) AS output_tokens,sum(cached_tokens) AS cached_tokens"""


def dashboard(c, q):
    def get(key, default=''):
        return q.get(key,[default])[0]
    today = prepare(c,get('tz','UTC'))
    week = today-timedelta(days=today.weekday())
    start = date.fromisoformat(get('start') or (today-timedelta(days=29)).isoformat())
    end = date.fromisoformat(get('end') or today.isoformat())
    if not 0<=(end-start).days<=365:
        raise ValueError('请选择不超过 366 天的日期范围。')
    clauses, args = [], []
    for key in ('project_id','model','provider','destination','kind','status','job_id'):
        value = get(key)
        if value:
            clauses.append(f'{key}=?')
            args.append(int(value) if key in ('project_id','job_id') else value[:240])
    base = ' WHERE '+' AND '.join(clauses) if clauses else ' WHERE 1=1'
    active = base+' AND day BETWEEN ? AND ?'
    slice_args = [*args,start.isoformat(),end.isoformat()]
    totals = {}
    for label, fragment, bounds in (
        ('all','',[]),('today',' AND day=?',[today.isoformat()]),
        ('week',' AND day BETWEEN ? AND ?',[week.isoformat(),today.isoformat()]),
        ('last7',' AND day BETWEEN ? AND ?',[(today-timedelta(days=6)).isoformat(),today.isoformat()]),
        ('range',' AND day BETWEEN ? AND ?',[start.isoformat(),end.isoformat()])):
        totals[label] = dict(c.execute(ROWS+' SELECT '+SUMMARY+' FROM visible'+base+fragment,[*args,*bounds]).fetchone())
    days = [dict(row) for row in c.execute(ROWS+' SELECT day,'+SUMMARY+' FROM visible'+active+' GROUP BY day ORDER BY day',slice_args)]
    split = [dict(row) for row in c.execute(ROWS+' SELECT day,model,provider,destination,kind,sum(total_tokens) tokens FROM visible'+active+
             ' GROUP BY day,model,provider,destination,kind ORDER BY day',slice_args)]
    costs = [dict(row) for row in c.execute(ROWS+' SELECT currency,sum(amount) amount,sum(CASE WHEN amount IS NULL THEN reserved_cost END) pending,count(amount) measured FROM visible'+active+
             ' AND currency IS NOT NULL GROUP BY currency',slice_args)]
    timing = [row[0] for row in c.execute(ROWS+' SELECT took_ms FROM visible'+active+' AND took_ms IS NOT NULL ORDER BY took_ms',slice_args)]
    percentiles = {f'p{p}': timing[(p*len(timing)+99)//100-1] if timing else None for p in (50,95)}
    page = max(1,min(100000,int(get('page','1'))))
    records = [dict(row) for row in c.execute(ROWS+' SELECT * FROM visible'+active+' ORDER BY sort_time DESC,key DESC LIMIT 30 OFFSET ?', [*slice_args,(page-1)*30])]
    filters = [dict(row) for row in c.execute(ROWS+' SELECT DISTINCT model,provider,destination,kind FROM visible ORDER BY model,provider')]
    return {'totals':totals,'days':days,'split':split,'costs':costs,'timing':{**percentiles,'samples':len(timing)},
            'records':records,'filters':filters,'page':page,'start':start.isoformat(),'end':end.isoformat(),'today':today.isoformat()}


def detail(c,key):
    prepare(c,'UTC')
    row = c.execute(ROWS+' SELECT * FROM visible WHERE key=?',(key,)).fetchone()
    if row is None:
        raise ValueError('找不到这条调用记录。')
    result = dict(row)
    if key.startswith('call-'):
        trace = c.execute('SELECT input_text,output_text FROM model_calls WHERE id=? AND expires>?',
                          (int(key[5:]),now().isoformat())).fetchone()
        if trace:
            result['input'] = json.loads(trace['input_text']) if trace['input_text'] is not None else None
            result['output'] = trace['output_text']
    return result
