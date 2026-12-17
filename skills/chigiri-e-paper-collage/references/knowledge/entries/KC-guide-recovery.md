---
candidate_id: KC-guide-recovery
candidate_sha256: a06fc92c66390c405850838f151140794e180a38f7fad26c99b7a40b338ef409
status: published
---

### Candidate KC-guide-recovery — 辅助线漏识别时先定位提取故障

**Stage:** guide extraction / geometry / review。
**Problem:** 鱼身裁片遗漏容易被误判为辅助线缺失。实际浅绿辅助线已存在，冻结提取器漏掉了远离强色锚点的弱线。
**Applies when:** 原始辅助线图中能看到连续边界，但二值提取图或分区结果没有该边界。
**Advice:** 对照同一位置的原辅助线 RGB、检测掩膜和分区，先区分“没画线”“线未提取”“分区归属错误”。确认已有线后保留原图、原辅助线和冻结提取结果，仅按可观察线像素做有范围、有证据的局部恢复，再复核裁片闭合与归属。
**Exceptions:** 不能因此全局放宽色相/饱和度阈值，不能把原生绿色纹理或猜测的材质分界当线；线确实缺失或设计改变时仍需要相应修订。本例人工读线的少量接点有单独记录，不应宣称自动提取全部成功。

**Evidence:** [四处恢复裁片](../evidence/sha256/12fa547f8fea386fcfa17aa393da07fcbe384bd92a67d4da10095b9436733b03.png)
