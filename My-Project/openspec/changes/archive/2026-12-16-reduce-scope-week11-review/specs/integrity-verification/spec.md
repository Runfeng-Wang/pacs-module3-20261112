# Spec Delta

## REMOVED Requirements

### Requirement: R14 入库时建立受保护的基线
**Reason**: week11 需求评审时，课程老师明确本期不做完整性核查。受 HMAC 保护的基线只服务于核查，本期不再建立。
**Migration**: 入库时仍计算数据集、像素、元数据快照三个哈希，作为普通索引字段写入实例记录，只用于重复实例判定（见 image-ingest R7）和验收比对；不再有 HMAC、分块哈希和密钥。已有 runtime 目录需要重新初始化。

### Requirement: R15 完整性核查与分类报告
**Reason**: 同上，本期不做完整性核查。
**Migration**: 删除 `pacs verify` 命令和控制台的“完整性核查”页。客户原话中“库内图像必须与上传时保持一致，若发生变化应能发现并告警”列为本期不做，写入需求文档的“本期不做”。

### Requirement: R16 调阅前校验与默认阻断
**Reason**: 同上，本期不做完整性核查，调阅时也不再逐张校验和阻断。
**Migration**: C-MOVE / C-GET 直接读取库内文件发送（见 query-retrieve R10、R11）。原 R16 中“无损传输语法转换不告警”的行为保留，改为 query-retrieve 的 TC-R11-P2。
