# SPDX-License-Identifier: MPL-2.0
"""Native Move/Partial completion with atomic follow/shove and Undo.

Only edits of instances in the active cell are handled. Native edits are first
planned without mutation; their transaction is then replaced by one transaction
containing the original change plus route repairs. Undo/Redo is never watched as
an ordinary edit, and there is no background geometry polling.
"""
import math
import pya
from . import route_links
from .layout_helpers import edit_transaction
from .route_geometry import RoutingScene, occupied, centerline, region
from .route_planner import Route, SearchBudget
from . import component_follow
from .view_markers import clear_markers
from .router import ROUTER_PCELL_NAMES


def route_state(inst):
    if not inst.is_pcell() or inst.cell.pcell_declaration().name() not in ROUTER_PCELL_NAMES:
        return None
    if inst.is_regular_array(): return None
    params=inst.pcell_parameters_by_name()
    if not {'path_obj', 'target_layer', 'radius'} <= params.keys(): return None
    if not isinstance(params['path_obj'], pya.DPath): return None
    path=params['path_obj'].transformed(inst.dcplx_trans)
    pts=tuple((p.x,p.y) for p in path.each_point())
    if len(pts) < 2: return None
    a=math.degrees(math.atan2(pts[1][1]-pts[0][1],pts[1][0]-pts[0][0]))
    b=math.degrees(math.atan2(pts[-2][1]-pts[-1][1],pts[-2][0]-pts[-1][0]))
    layer=params['target_layer']
    return dict(inst=inst,points=pts,width=path.width,radius=params['radius']*inst.dcplx_trans.mag,
                layer=(layer.layer,layer.datatype),a=a,b=b,data=route_links.record(inst))


def snapshot(top):
    return [dict(inst=i,token=route_links.record(i).get('id'),name=i.cell.basic_name(),trans=i.dcplx_trans.dup(),cell=i.cell_index,
                 params=i.pcell_parameters_by_name() if i.is_pcell() else None,
                 array=(i.da.dup(),i.db.dup(),i.na,i.nb) if i.is_regular_array() else None,
                 route=route_state(i)) for i in top.each_inst()]


def locate(top,state):
    if state['token']:
        matches=[i for i in top.each_inst() if route_links.record(i).get('id')==state['token']]
    else:
        matches=[i for i in top.each_inst() if i.dcplx_trans==state['trans'] and
                 ((i.da,i.db,i.na,i.nb) if i.is_regular_array() else None)==state['array'] and i.cell.basic_name()==state['name'] and
                 (i.pcell_parameters_by_name()==state['params'] if state['params'] is not None else i.cell_index==state['cell'])]
    if len(matches)!=1: raise ValueError('Instance identity is ambiguous; edit cancelled.')
    return matches[0]


def changed(a,b):
    return a['trans']!=b['trans'] or a['array']!=b['array'] or a['cell']!=b['cell'] or a['params']!=b['params']


def endpoints(top,state,validate=True):
    pts=state['points']; a,b=state['a'],state['b']
    values=[(pts[0],a),(pts[-1],b)]
    for k,ref in enumerate(state['data'].get('ends',[])):
        value=route_links.resolve(top,ref)
        if value is None: continue
        xy,angle,width,layer=value
        if validate and (abs(width-state['width'])>1e-8 or layer!=state['layer']):
            raise ValueError('Connected port width or layer changed; reconnect this route.')
        values[k]=(xy,angle)
    return values


def repaired_guide(state,ends):
    pts=list(state['points'])
    for index,near,(xy,angle),old_angle in ((0,1,ends[0],state['a']),(-1,-2,ends[1],state['b'])):
        old=pts[index]; delta=math.radians(angle-old_angle)
        vx,vy=pts[near][0]-old[0],pts[near][1]-old[1]
        pts[near]=(xy[0]+vx*math.cos(delta)-vy*math.sin(delta),xy[1]+vx*math.sin(delta)+vy*math.cos(delta))
        pts[index]=xy
    try:
        _,length=centerline(pts,state['radius'])
        return Route(tuple(pts),length)
    except ValueError: return None


def plan_repairs(top,before,after,follow,shove,gap=0.):
    budget=SearchBudget()
    modified=[n for n,(a,b) in enumerate(zip(before,after)) if changed(a,b)]
    routes={n:s['route'] for n,s in enumerate(after) if s['route'] is not None}
    drivers=[n for n in modified if n in routes]
    affected=set(drivers)
    for n,s in routes.items():
        if follow and s['data'].get('ends'):
            ends=endpoints(top,s,validate=False)
            if any(math.dist(ends[k][0],s['points'][index])>1e-7 or
                   abs((ends[k][1]-angle+180)%360-180)>1e-7
                   for k,index,angle in ((0,0,s['a']),(1,-1,s['b']))):
                if n not in drivers:
                    endpoints(top,s)  # Validate an actual automatic reconnection.
                affected.add(n)
    if not affected and not shove: return {}
    movable={n for n,s in routes.items() if not s['data'].get('fixed',False)}
    if any(n not in movable for n in affected if n not in drivers):
        raise ValueError('A connected route is protected. Turn off Protect route before moving the component.')
    allowed=movable|set(drivers) if shove else affected
    bases={layer:occupied(top,layer,[routes[n]['inst'] for n in allowed])
           for layer in {s['layer'] for s in routes.values()}}
    footprints={}
    for n,s in routes.items():
        try: pts,_=centerline(s['points'],s['radius']); footprints[n]=region(pts,s['width'],top.layout().dbu)
        except ValueError:
            if n in drivers: raise
    reserved={layer:pya.Region() for layer in bases}
    plans={}; queue=list(drivers)+sorted(affected-set(drivers)); done=set()
    if shove:
        # New clearance settings do not repair unrelated, pre-existing spacing.
        # Route drivers enqueue their neighbors below; only moved components
        # can introduce another initial conflict here.
        changed_area=pya.Region()
        for n in modified:
            if n not in routes: changed_area.insert(after[n]['inst'].bbox())
        changed_area=changed_area.sized(math.ceil(gap/top.layout().dbu)+2)
        for n in sorted(allowed-affected):
            if n not in footprints or (footprints[n]&changed_area).is_empty(): continue
            s=routes[n]
            ends=endpoints(top,s,validate=False) if follow else [(s['points'][0],s['a']),(s['points'][-1],s['b'])]
            scene=RoutingScene(bases[s['layer']],top.layout().dbu,s['width'],s['radius'],ends,gap)
            if n in footprints and not scene.clear(Route(s['points'],0)): queue.append(n)
    while queue:
        budget.check()
        n=queue.pop(0)
        if n in done: continue
        if len(done)>=24: raise ValueError('This edit would move too many routes; split the edit into smaller steps.')
        s=routes[n]
        ends=endpoints(top,s,validate=False) if follow else [(s['points'][0],s['a']),(s['points'][-1],s['b'])]
        layer=s['layer']; dbu=top.layout().dbu
        scene=RoutingScene(bases[layer]+reserved[layer],dbu,s['width'],s['radius'],ends,gap)
        if n in drivers:
            _,length=centerline(s['points'],s['radius'])
            route=Route(s['points'],length)
            if any(math.dist(ends[k][0],s['points'][i])>dbu for k,i in ((0,0),(1,-1))):
                raise ValueError('Partial edit moved a connected endpoint; move the component instead.')
            if not scene.clear(route,True): raise ValueError('Edited route violates its clearance, bend geometry or a protected object.')
        else:
            route=scene.plan(*ends[0],*ends[1],s['data'].get('mode','manhattan'),repaired_guide(s,ends),budget=budget)
        plans[n]=route; done.add(n)
        pts,_=centerline(route.points,s['radius'])
        reserved[layer]+=region(pts,s['width']+4*dbu,dbu)
        if shove:
            exclusion=reserved[layer].sized(math.ceil(gap/dbu))
            for m in sorted(allowed-done):
                t=routes[m]
                if t['layer']==layer and m in footprints and not (footprints[m]&exclusion).is_empty():
                    if m not in queue: queue.append(m)
    return plans


class EditController(pya.QObject):
    def __init__(self,owner,view,manager):
        super().__init__()
        self.owner,self.view,self.manager=owner,view,manager
        self.before=None; self.top=None; self.busy=False; self.closed=False
        self.resizing=False; self.junctions=[]
        self.feedback_markers=[]
        self.feedback=None
        self._clear_feedback=self.clear_feedback
        view.on_cellview_changed += self._clear_feedback
        view.on_active_cellview_changed += self._clear_feedback
        self.canvas=None
        self.bind()
        self.timer=pya.QTimer(); self.timer.setSingleShot(True); self.timer.timeout=self.finish
        self._closing=self.close
        view.on_close += self._closing

    def bind(self):
        if self.canvas is None:
            self.canvas=self.view.widget().findChild('canvas')
            if self.canvas is not None: self.canvas.installEventFilter(self)

    def begin(self, resize=False):
        if self.before is not None or self.busy: return
        self.clear_feedback()
        try:
            runtime=self.owner.current_runtime()
        except ValueError:
            return
        context=runtime.active_context() if runtime else None
        if context is None or context['layout_view']!=self.view: return
        self.top=context['top_cell']
        if self.top.is_library_cell() or self.top.is_pcell_variant(): return
        before=snapshot(self.top)
        junctions=component_follow.connections(runtime,before) if resize or self.owner.follow.isChecked() else []
        self.shapes=tuple((l,tuple(s.to_s() for s in self.top.shapes(l).each())) for l in self.top.layout().layer_indexes())
        self.before=before
        self.resizing=resize; self.junctions=junctions
        self.edit_selection=[]
        if resize or self.owner.follow.isChecked():
            for selected in self.view.object_selection:
                if selected.is_cell_inst() and selected.path_length()==1:
                    element=next(selected.each_inst());inst=element.inst()
                    member=(element.ia(),element.ib()) if inst.is_regular_array() else None
                    self.edit_selection.extend((n,member) for n,s in enumerate(before) if s['inst']==inst)

    def eventFilter(self,obj,event):
        if self.closed or self.busy or self.view._destroyed(): return False
        kind=event.type()
        if kind==pya.QEvent.MouseButtonDblClick:
            self.owner.property_edits.watch()
        if kind not in (pya.QEvent.KeyPress,pya.QEvent.MouseButtonPress,pya.QEvent.MouseButtonRelease): return False
        if kind==pya.QEvent.KeyPress and (event.key()==pya.Qt.Key_Escape.to_i() or
            (event.key() in (pya.Qt.Key_Z.to_i(),pya.Qt.Key_Y.to_i()) and event.modifiers() & pya.Qt.ControlModifier)):
            self.before=None; self.timer.stop(); return False
        if kind==pya.QEvent.MouseButtonPress and self.view.mode_name() in ('move','partial'):
            self.clear_feedback()
        if not (self.owner.follow.isChecked() or self.owner.shove.isChecked()): return False
        if self.view.mode_name() not in ('move','partial'): return False
        if kind==pya.QEvent.MouseButtonPress:
            try:
                self.begin()
            except (ValueError, RuntimeError) as error:
                self.before = None
                self.owner.status.setText('Automatic repair unavailable: ' + str(error))
        if kind==pya.QEvent.MouseButtonRelease: self.timer.start(0)
        return False

    def finish(self):
        if self.before is None or self.busy: return
        if self.view.is_transacting():
            self.timer.start(30); return
        before=self.before; self.before=None
        try:
            runtime=self.owner.current_runtime()
        except ValueError:
            return
        context=runtime.active_context() if runtime else None
        if context is None or context['top_cell']!=self.top or context['layout_view']!=self.view: return
        after=snapshot(self.top)
        # Do not replay shape edits, deletion, insertion or another action.
        if len(after)!=len(before): return
        aligned=[]
        for a in before:
            matches=[b for b in after if (b['token']==a['token'] if a['token'] else b['inst']==a['inst'])]
            if len(matches)!=1: return
            aligned.append(matches[0])
        after=aligned
        shapes=tuple((l,tuple(s.to_s() for s in self.top.shapes(l).each())) for l in self.top.layout().layer_indexes())
        if shapes!=self.shapes: return
        modified=[n for n,(a,b) in enumerate(zip(before,after)) if changed(a,b)]
        if not modified: return
        self.busy=True
        restore=None
        issues=[]
        def apply_native():
            for n in modified:
                inst=locate(self.top,before[n]); desired=after[n]
                if desired['params'] is not None: inst.change_pcell_parameters(desired['params'])
                inst.dcplx_trans=desired['trans']
                if desired['array'] is not None:
                    inst.da,inst.db,inst.na,inst.nb=desired['array']

        def report_issues():
            self.feedback=(context,issues)
            self.redraw_feedback()
            self.owner.status.setText(('Dimensions updated' if self.resizing else 'Move applied')+
                                      ' · Check %d connection(s)'%len(issues))
            self.owner.status.setToolTip('\n'.join(dict.fromkeys(i['message'] for i in issues)))
        try:
            try:
                bridges=[]
                if self.resizing:
                    if not self.owner.follow.isChecked(): return
                    plans,bridges,issues=component_follow.plan(runtime,self.top,before,after,self.junctions,
                        self.owner.route_clearance(runtime),self.owner.route_mode(runtime))
                else:
                    plans=plan_repairs(self.top,before,after,self.owner.follow.isChecked(),self.owner.shove.isChecked(),self.owner.route_clearance(runtime))
                    if self.owner.follow.isChecked():
                        bridges,issues=component_follow.direct_moves(runtime,self.top,before,after,self.junctions,
                            plans,self.owner.route_clearance(runtime),self.owner.route_mode(runtime))
            except (ValueError,RuntimeError) as error:
                if self.resizing:
                    affected=[j for j in self.junctions if any(n in modified for n,_,_ in j[0])]
                    issues=component_follow.unresolved(runtime,after,affected,str(error))
                    report_issues(); return
                restore=before
                self.manager.undo()
                self.manager.transaction('Rejected waveguide edit'); self.manager.commit()
                self.owner.status.setText('Edit cancelled: '+str(error)); return
            if not plans and not bridges:
                if issues: report_issues()
                return
            # Replace the just-finished native edit, preserving one-step Undo.
            description=self.manager.transaction_for_undo()
            restore=before
            if self.resizing or bridges: self.view.object_selection=[]
            self.manager.undo()
            try:
                with edit_transaction(self.view, description+' + waveguides'):
                    apply_native()
                    for n,route in plans.items():
                        inst=locate(self.top,after[n] if n in modified else before[n]); width=after[n]['route']['width']
                        path=pya.DPath([pya.DPoint(*p) for p in route.points],width).transformed(inst.dcplx_trans.inverted())
                        inst.change_pcell_parameter('path_obj',path)
                    for bridge in bridges:
                        path=pya.DPath([pya.DPoint(*p) for p in bridge['points']],bridge['width'])
                        target=next(wg for wg in runtime.definition.process.waveguides if wg.pair('core')==bridge['layer'])
                        cell=runtime.router.create_cell(context['layout'],path,runtime.router.get_default_radius(),target)
                        inst=self.top.insert(pya.DCellInstArray(cell.cell_index(),pya.DTrans()))
                        refs=[route_links.reference((locate(self.top,after[n]),),name,(member,)) for n,name,member in bridge['refs']]
                        route_links.attach_references(inst,refs,self.owner.route_mode(runtime))
                    self.view.add_missing_layers()
            except Exception as error:
                if self.resizing or bridges:
                    # Bridge creation failure must preserve the native edit.
                    with edit_transaction(self.view, description):
                        apply_native()
                    restore=after
                    affected=[j for j in self.junctions if any(n in modified for n,_,_ in j[0])]
                    current=[dict(s,inst=locate(self.top,s)) for s in after]
                    issues=component_follow.unresolved(runtime,current,affected,str(error))
                    report_issues(); return
                self.owner.status.setText('Edit cancelled: '+str(error))
                return
            restore=after
            self.owner.status.setText('Updated %d waveguide(s) · Ctrl+Z undoes the whole edit'%(len(plans)+len(bridges)))
            if issues: report_issues()
        finally:
            self.busy=False
            if restore is not None and (self.resizing or bridges):
                selection=[]
                for n,member in self.edit_selection:
                    selected=pya.ObjectInstPath(); selected.cv_index=context['cell_view'].index()
                    selected.top=self.top.cell_index()
                    inst=locate(self.top,restore[n])
                    selected.append_path(pya.InstElement(inst,*member) if member is not None else pya.InstElement(inst))
                    selection.append(selected)
                self.view.object_selection=selection

    def clear_feedback(self, *args):
        clear_markers(self.feedback_markers)
        self.feedback=None

    def redraw_feedback(self):
        clear_markers(self.feedback_markers)
        if self.feedback is not None:
            context,issues=self.feedback
            component_follow.show_issues(context,issues,self.feedback_markers)

    def close(self):
        if self.closed: return
        self.closed=True
        self.before=None
        self.clear_feedback()
        if not self.view._destroyed():
            self.view.on_close -= self._closing
            self.view.on_cellview_changed -= self._clear_feedback
            self.view.on_active_cellview_changed -= self._clear_feedback
        self.timer.stop(); self.timer._destroy()
        if self.canvas is not None and not self.canvas._destroyed(): self.canvas.removeEventFilter(self)
