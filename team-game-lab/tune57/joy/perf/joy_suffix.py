"""Experimental shortcut when only one complete native command can still be decoded."""
import os,time
from types import SimpleNamespace
import joy_worker

class FinishUnique:
 def __init__(self,prior,choices,eos,max_tokens):
  self.prior,self.eos,self.limit=prior,eos,max_tokens
  self.pending=list(zip(prior.paths,choices,strict=True))
  self.prefix=[];self.selected=None;self.saved=0
 def __call__(self,token):
  if self.eos(token):return True
  self.prefix.append(int(token))
  n=len(self.prefix)
  self.pending=[(p,label)for p,label in self.pending if p[:n]==self.prefix]
  # At the idle prefix the grammar is open and every token remains possible.
  if self.prefix==self.prior.idle[:n] or not self.prior.strength:return False
  if len(self.pending)!=1:return False
  path,choice=self.pending[0]
  if not n<len(path)<=self.limit:return False
  self.selected=choice;self.saved=len(path)-n
  return True

def execute(generate,prior,candidates,model,processor,*args,**kwargs):
 start=time.monotonic()
 tokenizer=processor.tokenizer
 old=tokenizer.stopping_criteria
 fast=os.getenv('AUTOPLAY_JOY_SUFFIX')=='1'
 stopper=None
 try:
  if fast:
   old.reset(model.config.eos_token_id)
   stopper=FinishUnique(prior,candidates,old,kwargs['max_tokens'])
   kwargs['stopping_criteria']=stopper
  out=generate(model,processor,*args,**kwargs)
 finally:
  if fast:tokenizer.stopping_criteria=old
 joy_worker.trace(dict(steering_ms=1000*(time.monotonic()-start),short=fast,suffix=stopper.saved if fast else 0,
                       generated=getattr(out,'generation_tokens',None),prefill_tps=getattr(out,'prompt_tps',None),decode_tps=getattr(out,'generation_tps',None)))
 return SimpleNamespace(text=stopper.selected) if stopper and stopper.selected is not None else out
