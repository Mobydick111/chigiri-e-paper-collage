---
candidate_id: KC-texture-depth
candidate_sha256: ff929c018dc87f93cda61bc90601a4304097496c7edd7214ac1c648da0c03039
status: published
---

### Candidate KC-texture-depth — 有纹理不等于有明暗层次

**Stage:** source selection / grading / review。
**Problem:** 旧鱼背的水纹是清楚的，但大纸面仍平匀、死板。统一中位色和合格的纹理统计没有保住参考中的空间明暗变化。
**Applies when:** 用户或参考要求大裁片内有可见的反光/渐变，而现有裁片只有细碎纹理，或总体颜色正确但纸面缺乏层次。
**Advice:** 先在原生素材中找真实明暗变化，并检查其方向、范围、尺寸与裁片形态的关系；再用有界调色保留它。原图、完整原尺寸取样、调色后裁片和整图应一起看。必要时用沿长轴/形态方向的分区亮度作诊断，不能把全局均值、标准差或高频纹理分数当作空间层次的证明。
**Exceptions:** 不要求每张纸都有渐变；参考支持的平色、小图形眼部和普通支撑面可以平。分区统计只是诊断，不能自动批准模糊、场景残留或不合适的反光。约 30 级明暗变化是本例证据，不是通用目标；不能绘制或生成缺失的纹理/受光来补数值。

**Evidence:** [完整原生鱼背取样](../evidence/sha256/e9249ce60676aad9c38a85adbe59f34401948089f16dca46f9474e4c0954f50f.png) · [鱼背前后对比](../evidence/sha256/c1fe0426de7417dae68b5670a43dc5996eeacc5b6d97e0b2f25d0abfdd97be1d.png)
