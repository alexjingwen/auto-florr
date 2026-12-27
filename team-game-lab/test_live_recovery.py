import unittest
from unittest.mock import Mock,patch
from pathlib import Path
import tempfile
import florr_status as fs
import team_mc as mc
import team_ego as ego
import team_live as tl


class GatherTests(unittest.TestCase):
    def setUp(self):
        target=dict(kind='gather',name='oak_log',at={'x':4,'y':65,'z':1},visible=False,distance=4)
        self.state=dict(gameMode='survival',health=20,life=1,pos=dict(x=1,y=65,z=1),inventory=[],options=[target])
        self.role=mc.nearby_log(self.state,[])
        self.bot=Mock()
        check=patch('team_runtime.check_memory')
        check.start()
        self.addCleanup(check.stop)

    def test_exact_target_moves_in_list(self):
        dirt=dict(self.state['options'][0],name='dirt')
        self.bot._request.return_value={'data':dict(self.state,options=[dirt,*self.state['options']])}
        mc.verified_interaction(self.bot,self.state,self.role)
        self.bot.perform.assert_called_once_with(1)

    def test_stale_target_or_respawn(self):
        for state in [dict(self.state,life=2),dict(self.state,health=0),dict(self.state,gameMode='creative'),
                      dict(self.state,options=[dict(self.state['options'][0],at={'x':3})]),
                      dict(self.state,options=self.state['options']*2)]:
            self.bot._request.return_value={'data':state}
            self.assertIsNone(mc.verified_interaction(self.bot,self.state,self.role))
        self.bot.perform.assert_not_called()

    def test_danger_and_blocked(self):
        point=self.state['options'][0]['at']
        self.assertIsNone(mc.nearby_log(self.state,[point]))
        self.state['options'][0]['unsafe']=True
        self.assertIsNone(mc.nearby_log(self.state,[]))

    def test_block_change_does_not_count_as_pickup(self):
        self.bot._request.return_value={'data':self.state}
        self.bot.perform.return_value={'ok':True,'detail':'block changed'}
        with patch('mc_controller.start',return_value=self.bot):
            r=mc.wood_run(1,1,25565,1)
        self.assertFalse(r['success'])
        self.assertEqual(r['logsAdded'],0)
        self.bot.stop.assert_called_once()

    def test_pickup_exits_when_goal_met(self):
        self.bot._request.side_effect=[{'data':self.state},{'data':self.state},
            {'data':dict(self.state,inventory=[['oak_log',1]])}]
        self.bot.perform.return_value={'ok':True,'detail':'block changed'}
        with patch('mc_controller.start',return_value=self.bot):
            r=mc.wood_run(1,4,25565,1)
        self.assertTrue(r['success'])
        self.assertEqual(r['logsAdded'],1)
        self.bot.perform.assert_called_once()


class RecoveryTests(unittest.TestCase):
    @patch('team_ego.recovery_points',side_effect=[{'A':[1396,865,698,470]},{'A':[1396,865,700,460]}])
    def test_moving_button(self,points):
        send=Mock()
        with self.assertRaises(fs.Stopped):
            ego.checked_start(Mock(),send,['A'])
        send.assert_not_called()

    def test_input_gate(self):
        live=tl.Live(Mock(),None,Mock(),'AB')
        for state in ('afk','unknown'):
            self.assertFalse(live.needs_recovery(dict(A='offline',B=state)))
        self.assertFalse(live.needs_recovery(dict(A='offline')))
        self.assertTrue(live.needs_recovery(dict(A='offline',B='playing')))

    @patch('team_runtime.check_memory')
    @patch('team_vision.log')
    @patch('florr_status.publish')
    @patch('florr_status.time.sleep')
    @patch('florr_status.approve',return_value=True)
    @patch('florr_status.classify',side_effect=lambda p:Path(p).read_text())
    def test_lock_free_approval_and_reentry(self,classify,approve,*mocks):
        with tempfile.TemporaryDirectory() as d:
            img=Path(d)/'state'
            states=iter(['lobby','lobby','playing'])
            def capture():
                img.write_text(next(states))
                return {'A':img}
            cam=fs.Monitor(capture)
            start=Mock()
            live=tl.Live(cam,None,start,'A')
            approve.side_effect=lambda *a:not live.io.locked()
            live.recover()
            start.assert_called_once_with(['A'],reconnect=False)
            self.assertEqual(cam.attempted,{'A'})
            self.assertEqual(cam.states,{'A':'playing'})
            live.cancel.set()
            with self.assertRaises(tl.Cancelled):
                live.recover()
            self.assertEqual(start.call_count,1)


class TransportTests(unittest.TestCase):
    @patch('qwen_planner.time.sleep')
    @patch('qwen_planner.urllib.request.urlopen')
    def test_gateway_retry_is_bounded(self,open_url,sleep):
        import qwen_planner as q
        import urllib.error,io
        def error(code):
            return urllib.error.HTTPError('http://localhost',code,'test',{},None)
        open_url.side_effect=[error(502),error(503),io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')]
        self.assertEqual(q.request_plan('request'),'ok')
        self.assertEqual(open_url.call_count,3)
        self.assertEqual(sleep.call_count,2)
        open_url.reset_mock()
        open_url.side_effect=error(403)
        with self.assertRaises(urllib.error.HTTPError):q.request_plan('request')
        self.assertEqual(open_url.call_count,1)
        open_url.reset_mock()
        open_url.side_effect=[error(502) for _ in range(3)]
        with self.assertRaises(urllib.error.HTTPError):q.request_plan('request')
        self.assertEqual(open_url.call_count,3)

    def test_timeout_retries_read_only(self):
        import subprocess
        timeout=subprocess.TimeoutExpired('browser',35)
        read=Mock(side_effect=[timeout,'ready'])
        self.assertEqual(ego.read_pages(read,'capture',dict(claim=False)),'ready')
        self.assertEqual(read.call_count,2)
        claim=Mock(side_effect=timeout)
        with self.assertRaises(fs.Stopped):ego.read_pages(claim,'capture',dict(claim=True))
        self.assertEqual(claim.call_count,1)
        read=Mock(side_effect=timeout)
        with self.assertRaises(fs.Stopped):ego.read_pages(read,'capture',dict(claim=False))
        self.assertEqual(read.call_count,2)

    def test_round_summary_is_not_a_slot_receipt(self):
        role=dict(task='play',text='gather')
        self.assertFalse(mc.idle_goal([dict(roles={'A':role},inputs=0)],'A',role))

    @patch('team_runtime.check_memory')
    def test_recipe_change_rejected(self,check):
        o=dict(kind='craft',name='oak_planks',count=4,cost=['oak_log×1'],table=False)
        state=dict(gameMode='survival',health=20,life=1,inventory=[['oak_log',1]],options=[o])
        text,route=next(iter(mc.interactions(state).items()))
        role=dict(task='play',text=text,route=route)
        bot=Mock()
        bot._request.return_value={'data':dict(state,options=[dict(o,cost=['oak_log×2'])])}
        self.assertIsNone(mc.verified_interaction(bot,state,role))
        bot.perform.assert_not_called()
        bot._request.return_value={'data':state}
        mc.verified_interaction(bot,state,role)
        bot.perform.assert_called_once_with(0)

    def test_non_harvest_options(self):
        for kind,name in [('eat','rotten_flesh'),('place','oak_log'),('craft','diamond_axe')]:
            self.assertFalse(mc.native_option(dict(task='play',route=dict(kind=kind,name=name))))


class LiveResourceTests(unittest.TestCase):
    def test_one_afk_releases_pair(self):
        for other in ('playing','offline','unknown'):
            live=tl.Live(Mock(),None,Mock(),'AB')
            with self.assertRaises(tl.ModalWait):
                live.check_screen(dict(A='afk',B=other))

    def test_filter_preserves_real_index(self):
        state=dict(inventory=[['oak_planks',8]],options=[
            dict(kind='equip',name='jungle_sapling'),
            dict(kind='craft',name='oak_planks',count=4,cost=['oak_log×1']),
            dict(kind='equip',name='wooden_pickaxe')])
        self.assertEqual([o['index'] for o in mc.planning_offers(state).values()],[2])

    def test_skip_irrelevant_recipe(self):
        state=dict(options=[dict(kind='craft',name='jungle_slab',count=6,cost=['jungle_planks×3'])])
        self.assertFalse(mc.planning_offers(state))

    @patch('cv2.imread',return_value=None)
    @patch('florr_status.classify',return_value='offline')
    @patch('florr_status.read_disconnect',return_value=None)
    def test_recheck_dialog_before_input(self,*mocks):
        with self.assertRaises(fs.Stopped):
            ego.recovery_points({'A':'changed.png'},['A'],True)

    def test_no_tool_switch_loop_in_canopy(self):
        state=dict(selected='wooden_axe',options=[
            dict(kind='gather',name='jungle_log',distance=6.5,visible=False),
            dict(kind='gather',name='crafting_table',distance=2.8,visible=True),
            dict(kind='equip',name='wooden_pickaxe')])
        self.assertEqual([o['name'] for o in mc.planning_offers(state).values()],['jungle_log'])

    def test_place_only_missing_table(self):
        state=dict(options=[dict(kind='place',name=n) for n in ('jungle_log','jungle_planks','crafting_table')])
        self.assertEqual([o['index'] for o in mc.planning_offers(state).values()],[2])
        state['workstation']='crafting_table'
        self.assertFalse(mc.planning_offers(state))


class SteeringTests(unittest.TestCase):
    @patch('florr_actor.steering_choices',return_value=[[5,6],[-5,6]])
    @patch('team_runtime.infer')
    def test_only_selected_gameplay(self,infer,choices):
        import florr_actor as actor
        role=dict(task='play',intent='travel',text='探索')
        def run():
            return actor.field_prediction('A','test',None,role,dict(idle=True),None)
        infer.return_value=dict(action=dict(mouse=dict(dx=5,dy=6),keys_33ms=[[]]*6),diagnostics=dict(selected=True))
        self.assertTrue(run()['radial'])
        infer.return_value['diagnostics']['selected']=False
        self.assertIsNone(run()['action'])
        infer.return_value['diagnostics']['selected']=True
        infer.return_value['action']['keys_33ms']=[['LB']]
        self.assertIsNone(run()['action'])
        role['task']='wait'
        self.assertIsNone(run()['action'])
        self.assertEqual(infer.call_count,3)

class DefeatTests(unittest.TestCase):
    @patch('team_runtime.check_memory')
    @patch('team_vision.log')
    @patch('florr_actor.defeat_control',return_value=('继续',625,496,145,41))
    def test_only_confirmed_player_once(self,*mocks):
        start=Mock()
        live=tl.Live(Mock(),None,start,'AB')
        live.camera.attempted={'A','B'}
        live.camera.recovered={'A'}
        plan=dict(roles=dict(A=dict(task='recover'),B=dict(task='play')))
        self.assertTrue(live.continue_defeat(dict(A='a',B='b'),plan))
        self.assertFalse(live.continue_defeat(dict(A='a',B='b'),plan))
        start.assert_called_once_with(['A'],reconnect='continue')
        self.assertEqual(live.camera.attempted,{'B'})
        self.assertEqual(live.camera.recovered,{'A'})

    @patch('florr_status.classify',return_value='afk')
    def test_no_continue_during_check(self,*mocks):
        with self.assertRaises(fs.Stopped):
            ego.recovery_points({'A':'test'},['A'],'continue')

class LobbyAnimationTests(unittest.TestCase):
    @patch('team_ego.recovery_points')
    def test_require_settled_pair_after_jitter(self,points):
        p={'A':[1396,865,698,471]}
        q={'A':[1396,865,698,470]}
        send=Mock()
        points.side_effect=[p,q,p]
        with self.assertRaises(fs.Stopped):
            ego.checked_start(Mock(),send,['A'])
        send.assert_not_called()
        points.side_effect=[p,q,q]
        ego.checked_start(Mock(),send,['A'])
        send.assert_called_once_with(q,False)

class FoodTests(unittest.TestCase):
    @patch('team_runtime.check_memory')
    def test_only_safe_food_when_still_hungry(self,check):
        state=dict(gameMode='survival',health=13,life=1,food=16,inventory=[['apple',1]],
                   options=[dict(kind='eat',name=n) for n in ('rotten_flesh','apple')])
        offers=mc.planning_offers(state)
        self.assertEqual(len(offers),1)
        label,route=next(iter(offers.items()))
        self.assertEqual(route['name'],'apple')
        role=dict(task='play',text=label,route=route)
        bot=Mock()
        bot._request.return_value={'data':dict(state,food=20)}
        self.assertIsNone(mc.verified_interaction(bot,state,role))
        bot.perform.assert_not_called()
        bot._request.return_value={'data':state}
        mc.verified_interaction(bot,state,role)
        bot.perform.assert_called_once_with(1)


class TravelTests(unittest.TestCase):
    @patch('florr_actor.steering_choices',return_value=[[5,6],[-5,6]])
    @patch('team_runtime.infer')
    def test_keep_moving_when_clear(self,infer,choices):
        import florr_actor as actor
        role=dict(task='play',intent='travel',text='探索')
        infer.return_value=dict(action=dict(mouse=dict(dx=5,dy=6),keys_33ms=[[]]*6),diagnostics=dict(selected=True))
        stats=dict(_steering=True,_heading=[15,18])
        for delta,avoid in ((.5,None),(.001,[15,18])):
            r=actor.field_prediction('A','test',None,role,stats,delta)
            self.assertTrue(r['radial'])
            choices.assert_called_with(None,'travel',avoid)
