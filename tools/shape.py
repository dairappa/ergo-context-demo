import sys, boto3
m = boto3.client('context', region_name='ap-northeast-1').meta.service_model
def dump(s, ind=0, depth=0, seen=()):
    p = ' ' * ind
    if depth > 6 or s.name in seen: print(p + f'<{s.name}>'); return
    seen = seen + (s.name,)
    if s.type_name == 'structure':
        req = set(s.required_members)
        for k, v in s.members.items():
            extra = f' enum={v.enum}' if getattr(v, 'enum', None) else ''
            print(f'{p}{k}{"*" if k in req else ""}: {v.type_name} ({v.name}){extra}')
            if v.type_name in ('structure', 'list', 'map'): dump(v, ind + 2, depth + 1, seen)
    elif s.type_name == 'list':
        dump(s.member, ind, depth, seen) if s.member.type_name in ('structure', 'list') else print(p + f'[{s.member.type_name}]')
    elif s.type_name == 'map':
        print(p + 'map value:'); dump(s.value, ind + 2, depth + 1, seen) if s.value.type_name == 'structure' else None
for op in sys.argv[1:]:
    o = m.operation_model(op); print(f'### {op} input'); dump(o.input_shape)
    if '-o' in sys.argv[0:1]: pass
