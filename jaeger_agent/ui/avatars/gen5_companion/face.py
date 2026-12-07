"""Gen5's green companion, carried into the standard avatar/v1 contract.

Geometry/colors ported from JR_Gen5_Standalone_Mind/studio/avatar.js.
No demo imports: the shared player supplies expiring controls and mouth poses.
"""
import math
import numpy as np
from PIL import Image, ImageDraw
try:
    # The base every pack script uses: an alias the animation module installs while it loads this file.
    from plugin_core.mochi_animations import Animation
except ImportError:  # read outside the animation module
    class Animation:
        def __init__(self, w, h): self.w, self.h = w, h
        def on_event(self, event, **kwargs): ...


class Companion(Animation):
    def on_enter(self, emotion='neutral', **kwargs):
        self.emotion=emotion; self.state_param={}; self.mouth_param={}
        self.action_seq=0; self.action_started=0
        self.reaction_seq=0; self.reaction_started=0

    def render_into(self, t, frame_rgb):
        w,h=self.w,self.h; scale=min(w/400,h/300)*2
        state=self.state_param or {}; mouth=self.mouth_param or {}
        emotion=state.get('emotion',self.emotion)
        if state.get('act_seq',0)!=self.action_seq:
            self.action_seq=state.get('act_seq',0);self.action_started=t
        if state.get('reaction_seq',0)!=self.reaction_seq:
            self.reaction_seq=state.get('reaction_seq',0);self.reaction_started=t
        action=state.get('act',''); reaction=state.get('reaction','')
        age=t-self.action_started; react_age=t-self.reaction_started
        nod=math.sin(age*9)*8 if action=='nod' else 0
        x0,y0=w,h+(nod+math.sin(t/1.6)*2)*scale
        image=Image.new('RGB',(w*2,h*2),'white');draw=ImageDraw.Draw(image)
        def xy(x,y):return (x0+x*scale,y0+y*scale)
        def box(a,b,c,d):return (*xy(a,b),*xy(c,d))
        # Soft halo behind the shell, authored as vector geometry.
        for radius in range(145,25,-4):
            mix=(1-radius/145)*.22
            color=tuple(round(255*(1-mix)+c*mix) for c in (180,225,203))
            draw.ellipse(box(-radius,-radius,radius,radius),fill=color)
        draw.rounded_rectangle(box(-102,-81,102,86),radius=48*scale,fill='#193e34')
        draw.rounded_rectangle(box(-90,-69,90,73),radius=39*scale,fill='#eaf7ee')
        ink='#20694f'; width=max(1,round(7*scale))
        def line(points,fill=ink,stroke=width):
            draw.line([xy(x,y) for x,y in points],fill=fill,width=stroke,joint='curve')
            r=stroke/2
            for x,y in (points[0],points[-1]):
                cx,cy=xy(x,y);draw.ellipse((cx-r,cy-r,cx+r,cy+r),fill=fill)
        gaze=state.get('gaze',[0,0]);gx,gy=10*gaze[0],-7*gaze[1]
        blink=t%4.2<.13 or (reaction=='blink' and react_age<.25)
        jaw=float(mouth.get('jaw') or 0) if mouth.get('speaking',False) else 0
        roundness=float(mouth.get('round') or 0)
        for x in (-39,39):
            close=blink or (reaction=='wink' and react_age<.5 and x>0)
            if emotion=='joy' and jaw<.15:
                points=[(x+13*math.cos(a),-16-13*math.sin(a)) for a in np.linspace(0,math.pi,20)]
                line(points)
            else:
                eye_h=2 if close else (17 if emotion=='surprised' else 13)
                draw.ellipse(box(x+gx-10,-15+gy-eye_h,x+gx+10,-15+gy+eye_h),fill=ink)
            slope=(-5 if x<0 else 5) if emotion=='sad' else (4 if x<0 else -4) if emotion=='thinking' else 0
            line([(x-13,-41-slope),(x+13,-41+slope)])
        if jaw>.025:
            rx=max(8,22-roundness*11);ry=3+jaw*23
            draw.ellipse(box(-rx,35-ry,rx,35+ry),fill='#16392f')
        else:
            cy=25 if emotion=='sad' else 43
            line([(-18+36*u,(1-u)**2*33+2*(1-u)*u*cy+u*u*33) for u in np.linspace(0,1,30)])
        for x in (-65,65):draw.ellipse(box(x-12,13,x+12,23),fill='#9fd5ba')
        if action=='wave':line([(112,46),(130,-5),(143+math.sin(age*12)*8,-37)],stroke=round(12*scale))
        if action=='shake':image=image.rotate(math.sin(age*10)*5,resample=Image.Resampling.BICUBIC,fillcolor='white')
        frame_rgb[:]=np.asarray(image.resize((w,h),Image.Resampling.LANCZOS))
