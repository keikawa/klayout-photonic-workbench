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
        indices=endpoint.array_indices or (None,)*len(endpoint.chain)
        if len(indices)!=len(endpoint.chain):
            raise ValueError('Invalid array element path.')
        for inst,member in zip(endpoint.chain,indices):
            element_transform(inst,member)
            validate_write(inst)
        if endpoint.chain and sum(p.name == endpoint.port_name for p in read_ports(endpoint.chain[-1].cell)) != 1:
            raise ValueError('Connected port no longer exists or has a duplicate name.')


def identity(inst):
    data=record(inst)
    if not data.get('id'):
        data['id']=uuid.uuid4().hex
        write(inst,data)
    return data['id']


def element_transform(inst, member=None):
    """Array vectors are in the parent cell, outside the member transform."""
    if member is None:
        if inst.is_regular_array():
            raise ValueError('Select a specific array element.')
        return inst.dcplx_trans
    a,b=member
    if (not inst.is_regular_array() or not isinstance(a,int) or not isinstance(b,int)
            or not 0<=a<inst.na or not 0<=b<inst.nb):
        raise ValueError('Connected array element no longer exists.')
    offset=inst.da*a+inst.db*b
    return pya.DCplxTrans(1,0,False,offset.x,offset.y)*inst.dcplx_trans


def reference(chain, name, indices=()):
    indices=indices or (None,)*len(chain)
    if len(indices)!=len(chain): raise ValueError('Invalid array element path.')
    path=[]
    for inst,member in zip(chain,indices):
        element_transform(inst,member)
        token=identity(inst)
        path.append(token if member is None else dict(id=token,a=member[0],b=member[1]))
    return {'path':path, 'port':name}


def resolve(top, ref):
    if ref is None: return None
    cell=top; trans=pya.DCplxTrans()
    for token in ref['path']:
        member=(token['a'],token['b']) if isinstance(token,dict) else None
        identity=token['id'] if isinstance(token,dict) else token
        matches=[i for i in cell.each_inst() if record(i).get('id')==identity]
        if len(matches)!=1:
            raise ValueError('Connection target is missing or duplicated; reconnect this route.')
        inst=matches[0]; trans=trans*element_transform(inst,member); cell=inst.cell
    ports=[p for p in read_ports(cell) if p.name==ref['port']]
    if len(ports)!=1: raise ValueError('Connected port no longer exists.')
    p=ports[0]; t=trans*p.trans
    return ((t.disp.x,t.disp.y),t.angle,p.width*trans.mag,(p.layer.layer,p.layer.datatype))


def attach(inst, start, end, mode):
    # Assigning a property can relocate the instance. Share one wrapper for
    # ancestors common to both endpoints, including different array members.
    canonical, chains = [], []
    for endpoint in (start,end):
        chain=[]
        for item in endpoint.chain:
            shared=next((i for i in canonical if i==item),None)
            if shared is None:
                canonical.append(item);shared=item
            chain.append(shared)
        chains.append(chain)
    attach_references(inst,[reference(chain,e.port_name,e.array_indices)
                            for chain,e in zip(chains,(start,end))],mode)


def attach_references(inst, refs, mode):
    data={'id':uuid.uuid4().hex,'ends':refs,'mode':mode,'fixed':False}
    write(inst,data)
