import unittest,resume
class Guest(unittest.TestCase):
 def test_named(self):
  name=resume.TASKS["guest"][2]
  w=dict(text=name,conf=1,x=.17,y=.23,w=.18,h=.07)
  self.assertEqual(resume.label_box([w],name,[1000,1000]),(name,170,230,180,70))
  for rows in ([w,w],[dict(w,conf=.2)],[dict(w,text="Apple登录")],[w,dict(text="人机验证")],[w,dict(text="请确认")]):
   self.assertIsNone(resume.label_box(rows,name,[1000,1000]))
