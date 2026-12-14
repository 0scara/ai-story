"""JSON Schema contracts and semantic checks for local model output."""
import json
import re

TEXT = {'type': 'string', 'minLength': 1}
ID = {'type': 'integer'}


def array(items, minimum=1):
    return {'type': 'array', 'items': items, 'minItems': minimum}


def record(**fields):
    return {'type': 'object', 'properties': fields, 'required': list(fields),
            'additionalProperties': False}


METHOD = record(name=TEXT, purpose=TEXT, steps=array(TEXT), conditions=array(TEXT),
                pitfalls=array(TEXT))
BENCH = record(methods=array(METHOD))
PROFILE = record(**dict.fromkeys(
    ('genre', 'subgenre', 'market', 'mode', 'voice', 'pov', 'scene'), TEXT),
    limitations=array(TEXT, 0))
WRITING = record(methods=array(record(**METHOD['properties'], evidence=TEXT)),
                 style=record(voice=TEXT, pov=TEXT),
                 scene=record(setting=TEXT, conflict=TEXT, boundary=TEXT),
                 limitations=array(TEXT, 0))
GROUP = record(methods=array(record(**METHOD['properties'],
                                    source_ids=dict(array(ID, 2), uniqueItems=True))))
REVIEW = record(methods=array(record(**GROUP['properties']['methods']['items']['properties'],
                                     review=TEXT)))


def decode(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f'JSON 字段重复：{key}')
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(f'非法 JSON 数值：{value}')

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)


def validate(value, schema, path='$', source_ids=None):
    kind = schema['type']
    if type(value) is not {'object': dict, 'array': list, 'string': str, 'integer': int}[kind]:
        raise ValueError(f'{path} 必须为 {kind}')
    if kind == 'object':
        fields = schema['properties']
        for key in schema['required']:
            if key not in value:
                raise ValueError(f'{path}.{key} 缺失')
        for key, item in value.items():
            if key not in fields:
                raise ValueError(f'{path}.{key} 未定义')
            validate(item, fields[key], f'{path}.{key}', source_ids)
    elif kind == 'array':
        if len(value) < schema['minItems']:
            raise ValueError(f'{path} 至少需要 {schema["minItems"]} 项')
        for index, item in enumerate(value):
            validate(item, schema['items'], f'{path}[{index}]', source_ids)
        if schema.get('uniqueItems') and len(set(value)) != len(value):
            raise ValueError(f'{path} 来源重复')
    elif kind == 'integer':
        if source_ids is not None and value not in source_ids:
            raise ValueError(f'{path} 引用了未提供的来源')
    elif len(value) < schema['minLength'] or not any(x.isalpha() for x in value):
        raise ValueError(f'{path} 需要有意义的文字')
    elif re.sub(r'[\W_]+', '', value).casefold() in {
        'na', 'none', 'null', 'todo', 'tbd', '无内容', '待补充', '略', '占位'
    } or (path.endswith(('name', 'purpose', 'evidence')) or '[' in path) and value.strip() in {
        '未知', '无', '不详', '不适用'
    }:
        raise ValueError(f'{path} 含有占位内容')
