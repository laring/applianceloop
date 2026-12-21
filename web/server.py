import os
import sys,json,csv,subprocess,threading
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
sys.path.insert(0,str(Path(__file__).parent/'vendor'))
import yaml
ROOT=Path(__file__).parent
engine_host = f"127.0.0.1:{int(os.environ.get('IIINNOW_APPLIANCE_PORT', 8000))}".encode()
LOCK=threading.Lock()
def initial():
 return dict(source=(ROOT/'product.yaml').read_text(encoding='utf-8'),revision=1,issues=[],runs=[],contracts=[dict(name=n,status='待确认',owner=o) for n,o in [('工业设计 ↔ 结构','ID / ME'),('结构 ↔ 电子','ME / EE'),('电子 ↔ 固件','EE / FW'),('电子 ↔ 成本合规','EE / QA'),('设计 ↔ 包装','ID / PACK')]],history=[])
def read():
 return json.loads((ROOT/'state.json').read_text(encoding='utf-8')) if (ROOT/'state.json').exists() else initial()
def save(s):
 p=ROOT/'state.tmp';p.write_text(json.dumps(s,ensure_ascii=False),encoding='utf-8');p.replace(ROOT/'state.json')
def validate(source):
 p=yaml.safe_load(source)
 for k in ['meta','requirements','mech','electrical','cost','id','packaging','compliance','market']:
  if not isinstance(p.get(k),dict):raise ValueError('缺少对象章节 '+k)
 items=p['requirements'].get('items',[]);ids=[i.get('id','') for i in items]
 if any(not x.startswith('REQ-') for x in ids) or len(set(ids))!=len(ids):raise ValueError('需求 ID 必须唯一且以 REQ- 开头')
 return p
def check(s):
 p=validate(s['source']);results=[]
 def add(key,title,status,detail,owner):
  results.append(dict(key=key,title=title,status=status,detail=detail,owner=owner,mode='真实参数规则检查',revision=s['revision']))
 pcb=p['electrical']['pcb']['size_mm'];c=p['mech']['pcb_cavity_mm'];a,b=float(pcb['l']),float(pcb['w']);x,y=float(c['l']),float(c['w'])
 add('fit','机电包络','通过' if (a+4<=x and b+4<=y) or (b+4<=x and a+4<=y) else '失败','每边预留 2mm，仅参数比较，不代表三维装配通过','ME / EE')
 pins=[v['pin'] for v in p['electrical']['pins']];known=[v for v in pins if v!='TBD']
 add('pins','引脚契约','失败' if len(set(known))!=len(known) else '待验证' if 'TBD' in pins else '通过','检查重复分配；TBD 必须完成选型','EE / FW')
 names=[p['meta']['product_name'],p['id']['logo_text'],p['packaging']['product_name_on_box']]
 add('name','品牌一致性','通过' if len(set(names))==1 else '失败','产品名 / Logo / 包装名称一致性','ID / PACK')
 rows=list(csv.DictReader((ROOT/'bom.csv').open(encoding='utf-8')));total=sum(float(r['qty'])*float(r['unit_cost_rmb']) for r in rows)
 add('cost','BOM 成本','失败' if total>float(p['cost']['target_bom_rmb']) else '待验证' if any(float(r['unit_cost_rmb'])<=0 for r in rows) else '通过',f'已填报价合计 ¥{total:.2f}；零报价为未知成本','EE / COST')
 add('cert','合规清单','待验证','认证适用性、RoHS 证据需要人工复核','QA')
 for key,title in [('erc','KiCad ERC / DRC'),('cad','CAD 干涉 / DFM'),('fw','固件编译 / 测试')]:
  results.append(dict(key=key,title=title,status='未接入',detail='未执行真实工具；无通过证据',owner='工程负责人',mode='真实工具未执行',revision=s['revision']))
 for r in results:
  issue=next((i for i in s['issues'] if i['key']==r['key']),None)
  if r['status'] in ['失败','待验证']:
   if issue:issue.update(status='待处理' if issue['status']=='已关闭' else issue['status'],detail=r['detail'])
   else:s['issues'].append(dict(id='ISS-'+str(len(s['issues'])+1).zfill(3),key=r['key'],title=r['title'],detail=r['detail'],owner=r['owner'],status='待处理'))
  elif issue and r['status']=='通过':issue['status']='已关闭'
 s['runs'].insert(0,dict(revision=s['revision'],results=results));s['runs']=s['runs'][:30]
class Handler(BaseHTTPRequestHandler):
 def reply(self,data,status=200):
  raw=json.dumps(data,ensure_ascii=False,default=str).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  if self.path=='/api/state':self.reply(read());return
  if self.path=='/':
   self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write((ROOT/'index.html').read_bytes().replace(b'127.0.0.1:8000', engine_host));return
  self.reply({'error':'不存在'},404)
 def do_POST(self):
  try:
   n=int(self.headers.get('Content-Length',0))
   if n>2000000:raise ValueError('内容过大')
   body=json.loads(self.rfile.read(n))
   with LOCK:
    s=read()
    if body.get('revision')!=s['revision']:self.reply({'error':'版本已更新，请刷新'},409);return
    if self.path=='/api/spec':
     validate(body['source']);s['history'].insert(0,dict(revision=s['revision'],source=s['source']));s['source']=body['source'];s['revision']+=1
    elif self.path=='/api/check':check(s)
    elif self.path=='/api/issue':
     i=next(i for i in s['issues'] if i['id']==body['id']);i['status']=body['status'] if body['status'] in ['待处理','处理中'] else i['status']
    elif self.path=='/api/contract':
     s['contracts'][int(body['index'])].update(status=body['status'],revision=s['revision'])
    else:raise ValueError('未知操作')
    save(s);self.reply(s)
  except Exception as e:self.reply({'error':str(e)},400)
if __name__=='__main__':
 print('VPES: http://127.0.0.1:8020',flush=True);ThreadingHTTPServer(('127.0.0.1',8020),Handler).serve_forever()
