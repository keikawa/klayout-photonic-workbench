# SPDX-License-Identifier: MPL-2.0
"""Native Instance placement uses the selected waveguide, without changing recipes."""
import pya
from photonic_workbench import runtime, placement
from photonic_workbench.ports import read_ports


def check_placement(output):
    import photonic_workbench as pwb
    rt=next(r for r in runtime._runtimes.values() if r.definition.technology=='GeneralPhotonics')
    app=pya.Application.instance();mw=app.main_window();mw.resize(1200,800);mw.show()
    cv=mw.create_layout(rt.definition.technology,1);view=mw.current_view();ly=cv.layout()
    top=ly.create_cell('NATIVE_PCELL_PLACEMENT');cv.cell=top
    rt.router.watcher.timer.stop()
    for wg in rt.definition.process.waveguides:
        ly.layer(*wg.pair('core'))
    ly.layer(*rt.definition.process.layer_map['MET0.core'])
    view.add_missing_layers();view.max_hier_levels=999;view.zoom_box(pya.DBox(-50,-50,150,100))
    pya.QApplication.processEvents();mw.grab()
    canvas=view.widget().findChild('canvas')

    def select(pair):
        it=view.begin_layers()
        while not it.at_end():
            lp=it.current()
            if (lp.source_layer,lp.source_datatype)==pair:
                view.current_layer=it
                return
            it.next()
        raise AssertionError(pair)

    def mouse(kind,x,y):
        p=view.viewport_trans()*pya.DPoint(x,y)
        q=pya.QPointF(p.x*canvas.width/view.viewport_width(),(view.viewport_height()-p.y)*canvas.height/view.viewport_height())
        button=pya.Qt.NoButton if kind==pya.QEvent.MouseMove else pya.Qt.LeftButton
        buttons=pya.Qt.LeftButton if kind==pya.QEvent.MouseButtonPress else pya.Qt.NoButton
        pya.QApplication.sendEvent(canvas,pya.QMouseEvent(kind,q,button,buttons,pya.Qt.NoModifier))

    def click(x,y):
        for kind in (pya.QEvent.MouseMove,pya.QEvent.MouseButtonPress,pya.QEvent.MouseButtonRelease):mouse(kind,x,y)
        pya.QApplication.processEvents()

    def configure(name,params):
        view.switch_mode('select')
        view.set_config('edit-inst-lib-name',rt.definition.component_library)
        view.set_config('edit-inst-cell-name',name)
        view.set_config('edit-inst-pcell-parameters',params)
        view.commit_config()

    results=[]
    for i,(name,number,params) in enumerate([
        ('WG_Straight',1,'!length:##23.5;'),
        ('WG_MMI1x2',2,'!'),
        ('WG_Cross',1,'!'),
        ('WG_StraightRib',1,'!length:##20;'),
        ('GC_Focusing',2,'!'),
        ('GC_Focusing_Elliptic',1,'!')]):
        configure(name,params)
        pair=rt.definition.process.layer_map['WG%d.core'%number]
        select(pair)
        view.switch_mode('instance')
        before=list(top.each_inst())
        click(i*20,0)
        after=list(top.each_inst())
        assert len(after)==len(before)+1,(name,len(before),len(after))
        inst=after[-1]
        ports=read_ports(inst.cell)
        assert ports and all((p.layer.layer,p.layer.datatype)==pair for p in ports),(name,ports)
        values=inst.pcell_parameters_by_name()
        for key in ('layer','si_layer','core_layer'):
            if key in values:assert values[key]==pya.LayerInfo(*pair),(name,key,values[key])
        for key in ('rib_layer','slab_layer'):
            if key in values:assert values[key]==pya.LayerInfo(pair[0],6),(name,key,values[key])
        if name=='WG_Straight':assert values['length']==23.5
        results.append((name,number))
    view.switch_mode('select')
    # Reuse the Instance tool while changing the selected WG between placements.
    configure('WG_Straight','!length:##17;')
    select(rt.definition.process.layer_map['WG1.core'])
    view.switch_mode('instance');click(0,30)
    select(rt.definition.process.layer_map['WG2.core'])
    click(30,30)
    assert list(top.each_inst())[-1].pcell_parameters_by_name()['layer']==pya.LayerInfo(*rt.definition.process.layer_map['WG2.core'])
    view.switch_mode('select')
    # Scripted creation remains independent of the selection and uses defaults.
    old=ly.create_cell('WG_Straight',rt.definition.component_library,{})
    assert old.pcell_parameters_by_name()['layer']==pya.LayerInfo(*rt.definition.process.layer_map['WG0.core'])
    first=list(top.each_inst())[0]
    select(rt.definition.process.layer_map['WG3.core'])
    assert first.pcell_parameters_by_name()['layer']==pya.LayerInfo(*rt.definition.process.layer_map['WG1.core'])
    first.change_pcell_parameter('length',24)
    assert first.pcell_parameters_by_name()['layer']==pya.LayerInfo(*rt.definition.process.layer_map['WG1.core'])

    # Quoted semicolons, escape sequences and nested variants survive exactly.
    text='!label:"keep; layer:[layer:0/0]; \\"quote\\"";values:(#1,{"x"=>"a;b"});layer:[layer:0/0];width:0.7;'
    changed=placement._layer_parameters(text,{'layer':pya.LayerInfo(2,0)})
    assert 'label:"keep; layer:[layer:0/0]; \\"quote\\""' in changed
    assert 'values:(#1,{"x"=>"a;b"})' in changed and 'width:0.7;' in changed
    assert changed.endswith('layer:[layer:2/0];')
    assert placement._layer_parameters(changed,{'layer':pya.LayerInfo(2,0)})==changed
    configure('Elec_Resistor','!length:##31;')
    select(rt.definition.process.layer_map['WG2.core'])
    before=view.get_config('edit-inst-pcell-parameters')
    placement._hook.begin_create_instances(cv)
    assert view.get_config('edit-inst-pcell-parameters')==before
    configure('WG_Straight','!length:##12;')
    select(rt.definition.process.layer_map['MET0.core'])
    before=view.get_config('edit-inst-pcell-parameters')
    placement._hook.begin_create_instances(cv)
    assert view.get_config('edit-inst-pcell-parameters')==before
    # Toolbar adjacency survives reinstall and leaves no hook after uninstall.
    pwb.install()
    items=list(mw.menu().items('@toolbar'))
    assert items[-4:]==['@toolbar.photonic_workbench_route', '@toolbar.photonic_workbench_measure', '@toolbar.photonic_workbench_check', '@toolbar.photonic_workbench_extract']
    pwb.uninstall();assert placement._hook is None
    pwb.install()
    view.zoom_fit();mw.grab().save(str(output/'pcell-placement.png'))
    return dict(status='passed',native_placements=results,nonlayer_parameters_preserved=True,
                existing_cells_unchanged=True,script_defaults_unchanged=True,toolbar_adjacent=True)
