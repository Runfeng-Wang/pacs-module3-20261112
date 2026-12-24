"""Course signature profile CT4/v1. No private key or signing routine in the viewer."""
import base64
import hashlib
import json
from pathlib import Path

import numpy as np
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CREATOR = 'CTDESK_4Q_V1'
ZONE = ['左上', '右上', '左下', '右下']
KEYS = Path(__file__).with_name('trusted.json')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      allow_nan=False, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def evidence(ds, frame, pixels):
    h, w = pixels.shape
    parts = [pixels[y0:y1, x0:x1] for y0, y1 in ((0,h//2),(h//2,h))
             for x0, x1 in ((0,w//2),(w//2,w))]
    groups = {
        '患者': [str(ds.get(k, '')) for k in ('PatientID', 'PatientName', 'PatientBirthDate', 'PatientSex')],
        '检查': [str(ds.get(k, '')) for k in ('StudyDate', 'AccessionNumber', 'StudyDescription', 'SeriesDescription')],
        '几何': [frame.position, frame.orientation, frame.spacing, str(ds.get('FrameOfReferenceUID', ''))],
        '像素参数': [frame.slope, frame.intercept, frame.unit, frame.padding, frame.photo,
                   int(ds.BitsStored), int(ds.PixelRepresentation)]
    }
    return {'bind': [str(ds.SOPClassUID), frame.study, frame.series, frame.sop, frame.number,
                     int(ds.get('NumberOfFrames', 1)), h, w],
            'zones': [digest(a.astype('<i4').tobytes()) for a in parts],
            'fields': {k:digest(canonical(v)) for k,v in groups.items()}}


def check(ds, frame, pixels, keys):
    from compatibility import profile, verify_external
    frame.scheme=profile(ds)
    if frame.scheme not in ('无课程签名','CT4/v1'):
        return verify_external(frame.scheme,ds,frame,pixels)
    if frame.scheme=='无课程签名':
        if 'DigitalSignaturesSequence' in ds:
            return '未验证', '检测到标准 DICOM 签名，当前仅验证 CT4/v1'
        return '无签名', '没有可识别的课程签名，无法判断是否改动'
    try:
        block=ds.private_block(0x0011,CREATOR)
        items = json.loads(ds[block.get_tag(1)].value.rstrip(b'\0 '))
        if len(items) != int(ds.get('NumberOfFrames',1)):
            raise ValueError
        item = items[frame.number-1]
        body = item['body']
        if body['profile'] != 'CT4/v1':
            return '未验证','未知签名版本'
        kid = body['kid']
        if kid not in keys:
            return '未知密钥','未配置可信公钥 '+str(kid)[:40]
        public = Ed25519PublicKey.from_public_bytes(base64.b64decode(keys[kid],validate=True))
        public.verify(base64.b64decode(item['signature'],validate=True), canonical(body))
        now = evidence(ds,frame,pixels)
        if body['bind'] != now['bind']:
            return '失败','身份、帧号、尺寸或总帧数与签名不符'
        if len(body['zones']) != 4 or set(body['fields']) != set(now['fields']):
            raise ValueError
        changed = [ZONE[i]+'像素' for i,v in enumerate(now['zones']) if body['zones'][i]!=v]
        changed.extend(k+'字段' for k,v in now['fields'].items() if body['fields'][k]!=v)
        if changed:
            return '失败', '、'.join(changed)+'不符 · '+kid
        return '通过', '四区像素、四组字段与身份一致 · '+kid
    except InvalidSignature:
        return '失败', '签名或清单校验失败，无法可靠定位'
    except Exception:
        return '结构损坏','签名记录不可解析或公钥配置异常'
