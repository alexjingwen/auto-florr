"""Cross-check the Python and browser boundaries without launching a page."""
from pathlib import Path
import json
import subprocess
import unittest

import team_vision


class GamePacketTests(unittest.TestCase):
    def test_six_frames_aliases_and_no_chord_flattening(self):
        rows = [[], ['W', 'LShift', 'W'], ['KeyD', 'RIGHTSHIFT', 'Spacebar'],
                [], ['LMB', 'RMB', 'MMB'], ['One', 'Digit2', 'Left']]
        action = dict(mouse=dict(dx=8, dy=-4, wheel=-1), keys_33ms=rows)
        self.assertEqual(team_vision.packet(action), dict(dx=8, dy=-4, wheel=-1, keys=[
            [], ['Shift', 'w'], ['Shift', 'd', 'Space'], [], ['LB','RB','MB'], ['1','2','ArrowLeft']]))
        self.assertEqual(rows[1], ['W','LShift','W'])
        for key in "Tab Home End PageUp PageDown ; = , - . / ` [ \\ ] '".split():
            self.assertEqual(team_vision.packet({'keys_33ms':[[key]]})['keys'], [[key]])

    def test_browser_shortcuts_and_malformed_packets_drop_the_whole_action(self):
        for rows in ([['Control','w']], [['Shift','Tab']], [['Alt','Enter']],
                     [['Shift','Escape']], [['Tab'],['LB']], [['Delete']], [['F11']],
                     [['RCTRL','s']], [['Meta','q']], [['Caps']], [['PrintScreen']],
                     [['Cmd','Q']], [['Ctrl+W']], [[True]], [['K']], [[]]*7, [None], None):
            self.assertIsNone(team_vision.packet({'mouse':{'dx':9}, 'keys_33ms':rows}), rows)
        for mouse in ({'dx':True}, {'dy':10001}, {'wheel':-121}, {'dx':2.5}, False):
            self.assertIsNone(team_vision.packet({'mouse':mouse}))

    def test_menu_guard_is_not_widened(self):
        control=('确定', 5, 6, 12, 8)
        for row in (['Tab'],['Shift','LB'],['RB'],['Enter'],['W'],['MB']):
            pkt=team_vision.packet({'keys_33ms':[row]})
            self.assertIsNotNone(pkt)
            self.assertIsNone(team_vision.verified_pointer_action(control,control,[8,9],pkt,[100,80]))

    def test_all_python_aliases_and_shift_combinations_match_js(self):
        names=list(team_vision._GAME_KEYS)+['Alt','Meta','Control','F11','__proto__','Ctrl','Tab']
        rows=[[[k]] for k in names]+[[['Shift',k]] for k in names]
        source="""
import {readFileSync} from 'node:fs';
import {gameSlices} from './ego/adaptive.mjs';
const rows=JSON.parse(readFileSync(0,'utf-8'));
console.log(JSON.stringify(rows.map(keys=>gameSlices(keys))));
"""
        output=subprocess.check_output(['node','--input-type=module','-e',source],
            cwd=Path(__file__).parent,input=json.dumps(rows),text=True)
        py=[(team_vision.packet({'keys_33ms':r}) or {}).get('keys') for r in rows]
        self.assertEqual(py,json.loads(output))
