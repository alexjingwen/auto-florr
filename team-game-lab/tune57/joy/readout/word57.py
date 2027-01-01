"""Small text-conditioned policy for buttons absent from a closed vocabulary.
Only the complete raw, cursor-marked screens and a goal string are accepted.
"""
import cv2,numpy as np,os,json,time
from pathlib import Path
from functools import lru_cache
ROOT=Path.home()/'.dsh/team-game/training/policy38'
@lru_cache(maxsize=1)
def cursor():
 from button_actor import Cursor
 net=Cursor()
 net.load_weights(str(ROOT/'cursor36.safetensors'));net.eval()
 return net

def words(raw):
 from policy38_live import ocr
 return ocr(ROOT,raw)

def encode(raw,marked,text,read=words):
 from policy38_live import locate
 h,w=raw.shape[:2];item=[e for e in read(raw)if e['text'].strip()==text]
 u,v,score=locate(cursor(),raw,marked)
 # Learned recognition masks and visual cursor estimates in normalized image space.
 # There is no externally supplied target or current mouse position.
 if not np.isfinite([u,v,score]).all() or len(item)!=1:return np.zeros(5)
 a=item[0]
 if min(a['w'],a['h'])<=0:return np.zeros(5)
 return np.array([a['x']+a['w']*.5,a['y']+a['h']*.5,u/w,v/h,1.],dtype=float)

def fit(x,y):
 # Forecast mouse displacement on executed clicks only and jointly learn permission to abstain.
 x=np.array(x);y=np.array(y)
 keep=y[:,2]>0
 move=np.linalg.lstsq(x[keep],y[keep,:2],rcond=None)[0]
 button=np.linalg.lstsq(np.c_[x,np.ones(len(x))],y[:,2],rcond=None)[0]
 return dict(motion=move.tolist(),click=button.tolist())

def forward(params,x):
 return (x@np.array(params["motion"]),bool(np.r_[x,1]@np.array(params["click"])>.5))

def infer(raw,marked,text):
 params=json.loads(Path(__file__).with_name("word57.json").read_text())
 move,act=forward(params,encode(raw,marked,text))
 if not act or not np.isfinite(move).all():return None
 dx,dy=(move*np.array(raw.shape[1::-1])).round().astype(int).tolist()
 return dict(dx=dx,dy=dy,wheel=0,keys=[["LB"]]+[[] for _ in range(5)])
