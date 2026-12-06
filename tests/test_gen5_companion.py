"""Portable Gen5 face uses the shared avatar controls and frame stream."""
import time
from pathlib import Path
import pytest
import numpy as np
pytest.importorskip('jaeger_animation')
from jaeger_animation.adapters.math_adapter import MathAdapter
from jaeger_animation.avatar import open_body
PACK=Path(__file__).resolve().parents[1]/'jaeger_agent/ui/avatars/gen5_companion'

def test_live_mouth_gaze_and_action_change_rendered_pixels():
    p=MathAdapter();p.open(str(PACK/'face.py'),width=200,height=150,params={})
    try:
        def frame(state,mouth=None):
            p.set_runtime_param('state',state);p.set_runtime_param('mouth',mouth or {})
            return bytes(p.next_frame(.8).data)
        rest=frame({})
        assert frame({}, {'speaking':True,'jaw':.8,'round':.5})!=rest
        assert frame({'gaze':[1,-1]})!=rest
        assert frame({'act':'wave','act_seq':1})!=rest
        assert frame({})==rest
    finally:p.close()

def test_pack_stream_exposes_actions_and_honors_stop_and_expiry():
    body=open_body(pack=PACK,width=160,height=120,fps=24)
    try:
        assert set(body.offers['actions'])=={'nod','wave','shake'}
        assert 'wink' in body.offers['reactions']
        frames=body.frames()
        w,h,_,pixels=next(frames)
        deadline=time.monotonic()+5
        while not w or not any(pixels):
            assert not body.status and time.monotonic()<deadline
            w,h,_,pixels=next(frames)
        assert (w,h)==(160,120)
        assert body.control('act','wave',100)['ok']
        assert body.controller.snapshot()['act']=='wave'
        time.sleep(.15)
        assert body.controller.snapshot()['act']==''
        assert body.control('act','shake',5000)['ok']
        assert body.control('stop',None,1000)['ok']
        assert body.controller.snapshot()['act']==''
        frames.close()
    finally:body.close()
