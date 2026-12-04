# SPDX-License-Identifier: MPL-2.0
"""Connection identity on instances, persisted as one GDS-compatible property."""
import json
import uuid
import pya
from .ports import read_ports

PROPERTY = 126
PREFIX = 'pwb-route-v1:'


def record(inst):
    value=inst.property(PROPERTY)
    if not isinstance(value,str) or not value.startswith(PREFIX): return {}
    try: data = json.loads(value[len(PREFIX):])
    except (ValueError,TypeError): return {}
    return data if isinstance(data, dict) else {}


def validate_write(inst):
    previous=inst.property(PROPERTY)
    if previous is not None and not (isinstance(previous,str) and previous.startswith(PREFIX)):
        raise ValueError('Instance property 126 is already used by another application.')
    if previous is not None:
        try:
            if not isinstance(json.loads(previous[len(PREFIX):]), dict):
                raise ValueError()
        except (ValueError, TypeError):
            raise ValueError('Invalid Workbench instance record; repair it before routing.') from None


def write(inst, data):
    validate_write(inst)
    inst.set_property(PROPERTY, PREFIX + json.dumps(data, separators=(',', ':')))


def validate_attachment(start, end):
    """Check all writable endpoint identities before geometry or history changes."""
    for endpoint in (start, end):
        if any(inst.is_regular_array() for inst in endpoint.chain):
            continue
        for inst in endpoint.chain:
            validate_write(inst)
        if endpoint.chain and sum(p.name == endpoint.port_name for p in read_ports(endpoint.chain[-1].cell)) != 1:
            raise ValueError('Connected port no longer exists or has a duplicate name.')


def identity(inst):
    data=record(inst)
    if not data.get('id'):
        data['id']=uuid.uuid4().hex
        write(inst,data)
    return data['id']


def reference(chain, name):
    # Arrays are drawable endpoints, but tracking needs an unambiguous instance.
    if any(i.is_regular_array() for i in chain): return None
    return {'path':[identity(i) for i in chain], 'port':name}


def resolve(top, ref):
    if ref is None: return None
    cell=top; trans=pya.DCplxTrans()
    for token in ref['path']:
        matches=[i for i in cell.each_inst() if record(i).get('id')==token]
        if len(matches)!=1 or matches[0].is_regular_array():
            raise ValueError('Connection target is missing or duplicated; reconnect this route.')
        inst=matches[0]; trans=trans*inst.dcplx_trans; cell=inst.cell
    ports=[p for p in read_ports(cell) if p.name==ref['port']]
    if len(ports)!=1: raise ValueError('Connected port no longer exists.')
    p=ports[0]; t=trans*p.trans
    return ((t.disp.x,t.disp.y),t.angle,p.width*trans.mag,(p.layer.layer,p.layer.datatype))


def attach(inst, start, end, mode):
    attach_references(inst,[reference(start.chain,start.port_name),reference(end.chain,end.port_name)],mode)


def attach_references(inst, refs, mode):
    data={'id':uuid.uuid4().hex,'ends':refs,'mode':mode,'fixed':False}
    write(inst,data)
