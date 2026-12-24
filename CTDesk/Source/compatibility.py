"""Read-only signature adapters. Trust anchors come from the application only."""
import base64
import json
from functools import lru_cache
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

CONFIG = Path(__file__).with_name('profiles.json')
ZONES = dict(tl='左上', tr='右上', bl='左下', br='右下')


@lru_cache(maxsize=1)
def anchors():
    doc=json.loads(CONFIG.read_text('utf-8'))
    return {scheme:{name:base64.b64decode(raw,validate=True) for name,raw in keys.items()}
            for scheme,keys in doc.items()}


def profile(ds):
    tags=((0x0011,'CTDESK_4Q_V1','CT4/v1'),(0x0099,'CTHUB_Q4_SIG','CTHUB-Q4'),
          (0x7777,'CTWS_Q4_V1','CTWS-Q4'))
    names=[name for group,creator,name in tags for value in ds.private_creators(group)
           if str(value).strip()==creator]
    return names[0] if len(names)==1 else ('多重签名' if names else '无课程签名')


def verify_external(scheme,ds,frame,pixels):
    if scheme=='多重签名':
        return '未验证','发现多份签名声明，须独立核实'
    try:
        trust=anchors().get(scheme,{})
    except Exception:
        return '未验证','本机公钥表不可用'
    try:
        if scheme=='CTHUB-Q4':
            from profiles.hub.keys import TrustedKey,TrustedKeyRegistry
            from profiles.hub.verifier import verify_dataset
            registry=TrustedKeyRegistry(TrustedKey(k,v) for k,v in trust.items())
            result=verify_dataset(ds,registry,frame.number)
            if result.status=='passed':
                return '通过','控制清单、四区像素和字段一致'
            if result.reason in ('unknown_key','key_disabled'):
                return '未知密钥','没有启用对应的可信公钥'
            if result.status=='control_failed':
                return '失败','清单签名校验失败'
            if result.status.endswith('_failed'):
                bad=[ZONES.get(k,k)+'像素不符' for k,v in result.regions if v=='failed']
                labels={'geometry':'几何','identity':'身份','quantification':'定量','pixel_interpretation':'像素解释','enhanced_dimensions':'增强维度'}
                bad.extend(labels.get(k,k)+'字段不符' for k,v in result.instance_fields+result.frame_fields if v=='failed')
                return '失败','、'.join(bad) or '身份或字段不一致'
            return ('未验证' if result.status=='data_error' else '结构损坏'),str(result.reason)
        from profiles.ctws import codec,fields
        from profiles.ctws.verify import SignatureVerifier,TrustConfig
        doc=codec.read_payload(ds)
        if not doc or doc.get('version')!=1 or not doc.get('metadata_sig'):
            return '结构损坏','缺少签名载荷或字段签名'
        manifest=doc['manifest']
        kid=manifest['key_id']
        if kid not in trust:
            return '未知密钥','未信任该公钥，已停用旧教学密钥'
        if manifest.get('frames')!=1 or int(ds.get('NumberOfFrames',1))!=1:
            return '未验证','当前 CTWS 签名只支持单帧'
        if (manifest.get('algorithm')!='Ed25519' or manifest.get('digest')!='SHA-256'
            or manifest.get('frame_rule')!='1-based'
            or manifest.get('field_tags')!=[fields.tag_to_str(t) for t in fields.PROTECTED_FIELD_TAGS]):
            return '未验证','签名算法或保护字段与 CTWS 约定不符'
        if (manifest.get('study_uid'),manifest.get('series_uid'),manifest.get('sop_instance_uid'),
            manifest.get('sop_class_uid'),manifest.get('rows'),manifest.get('columns'))!=(
                frame.study,frame.series,frame.sop,str(ds.SOPClassUID),int(ds.Rows),int(ds.Columns)):
            return '失败','身份或尺寸绑定不符'
        if not 1<=int(manifest['pixel_interpretation']['bits_stored'])<=32:
            return '结构损坏','无效存储位数'
        t=TrustConfig('2',kid,Ed25519PublicKey.from_public_bytes(trust[kid]))
        res=SignatureVerifier().verify_frame(ds,frame.number,pixels,t,frame.sha256)
        if res.state.name in ('MALFORMED','NO_SIGNATURE'):
            return '结构损坏','签名记录不完整'
        if not res.control_ok:
            return '失败','控制清单未通过校验'
        bad=[ZONES[k.lower()]+'像素' for k,v in res.regions.items() if v is False]
        if not res.fields_ok:
            bad.append('元数据字段')
        if bad:
            return '失败','、'.join(bad)+'不符'
        if len(res.regions)!=4:
            return '结构损坏','分区不完整'
        return '通过','控制清单、四区像素和字段一致'
    except (ImportError,OSError):
        return '未验证','验签组件或协议定义不可用'
    except Exception:
        return '结构损坏','签名记录或字段解析失败'
