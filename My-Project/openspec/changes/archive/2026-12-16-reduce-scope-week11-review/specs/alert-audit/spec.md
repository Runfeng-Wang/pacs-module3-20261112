# Spec Delta

## REMOVED Requirements

### Requirement: R17 异常告警与正常操作零误报
**Reason**: week11 需求评审时，课程老师明确本期不做告警。
**Migration**: 原先产生告警的情况（未登记 / 地址不符 / 停用对端、越权服务、未知 C-MOVE 目的地、UID 冲突、存储失败、孤儿文件）改为在运行日志中记录 WARNING 或 ERROR，协议层的拒绝行为不变。删除 `pacs alerts` 命令、控制台的“告警”页，以及数据库的 alerts 表。

### Requirement: R18 哈希链审计与截断检测
**Reason**: week11 需求评审时，课程老师明确本期不做审计。
**Migration**: 关联、DICOM 操作、白名单变更、服务启停改为写普通运行日志（控制台 + runtime 目录下的 logs/pacs.log），不再有哈希链、HMAC、锚点文件、审计校验和导出。删除 `pacs audit` 命令、控制台的“审计”页，以及数据库的 audit 表。C-STORE 状态码 0xA701（审计锚点不可写）随之取消。
