from pathlib import Path
import zipfile,re,sys,json,hashlib
def block(s,k,t=0,optional=False):
 prefix='\n'+'\t'*t
 i=s.find(prefix+str(k)+'=\n')
 if i<0:
  if optional:return ''
  raise ValueError(k)
 return s[i:s.index(prefix+'}',i)+t+2]
def val(s,k,t=2,default=None):
 m=re.search('^'+'\t'*t+k+r'=\s*"?([^"\n\t]+)',s,re.M)
 if not m:return default
 return m[1]
def ids(s,k,t=2):return re.findall(r'\d+',block(s,k,t,True))
def snapshot(p):
 raw=p.read_bytes()
 import io
 with zipfile.ZipFile(io.BytesIO(raw)) as z:
  meta=z.read('meta').decode('utf8');s=z.read('gamestate').decode('utf8')
 if 'v4.6.2' not in meta:raise ValueError('需复核存档版本')
 players=re.findall(r'^\t\tcountry=(\d+)',block(s,'player'),re.M)
 if len(players)!=1:raise ValueError('仅支持单人存档')
 me=players[0];country=block(block(s,'country'),me,1)
 resources=block(block(country,'standard_economy_module',3),'resources',4)
 out=dict(date=val(meta,'date',0),save_sha256=hashlib.sha256(raw).hexdigest(),country=me,stockpile={k:val(resources,k,5) for k in ['minerals','energy','food','alloys','consumer_goods']},colonies=[])
 db={k:block(s,k) for k in ['planets','colony','construction','districts','zone_slots','zones','buildings']}
 names={}  # Portable version uses localization keys
 for cid in ids(country,'owned_planets'):
  c=block(db['colony'],cid,1);carrier=block(c,'carrier',2)
  if val(carrier,'type',3)!='planet':raise ValueError('非行星殖民地')
  pid=val(carrier,'reference',3);planet=block(db['planets'],pid,2)
  if val(planet,'colony',3)!=cid or val(planet,'owner',3)!=me:raise ValueError('归属不匹配')
  key=val(block(planet,'name',3),'key',4)
  rec=dict(colony_id=cid,planet_id=pid,name=names.get(key,key),controlled=val(planet,'controller',3)==me,automation=val(block(c,'automation',2),'enabled',3),districts=[],queue=[])
  for k in ['final_designation','num_pops','free_housing','free_amenities','stability','crime']:rec[k]=val(c,k)
  for did in ids(c,'districts'):
   d=block(db['districts'],did,1);zones=[]
   for slot in ids(d,'zone_slots'):
    zid=val(block(db['zone_slots'],slot,1),'zone')
    zones.append(val(block(db['zones'],zid,1),'type') if zid else None)
   rec['districts'].append(dict(type=val(d,'type'),level=val(d,'level',2,'0'),zones=zones))
  rec['buildings']=[val(block(db['buildings'],i,1),'type') for i in ids(c,'buildings_cache')]
  qid=val(planet,'build_queue',3);q=block(block(db['construction'],'queues',2),qid,3)
  if val(q,'type',4)!='planet' or val(block(q,'location',4),'id',5)!=pid or val(q,'owner',4)!=me:raise ValueError('队列归属异常')
  for item in ids(q,'items',4):
   it=block(block(db['construction'],'items',2),item,3)
   if val(it,'queue',4)!=qid:raise ValueError('订单归属异常')
   rec['queue'].append(dict(id=item,progress=val(it,'progress',4),required=val(it,'progress_needed',4),order=re.findall(r'^\t{4}(buildable_\w+)=',it,re.M),targets=re.findall(r'^\t{5}\w+="([^"]+)"',it,re.M)))
  out['colonies'].append(rec)
 return out
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 print(json.dumps(snapshot(Path(sys.argv[1])),ensure_ascii=False,indent=2))
