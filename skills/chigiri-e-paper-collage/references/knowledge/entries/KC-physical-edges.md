---
candidate_id: KC-physical-edges
candidate_sha256: 5ac36ef844d035d6113d151aa69fd013f8beb4155666735ed0d08ee5ff299509
status: published
---

### Candidate KC-physical-edges — 色彩分界不一定是纸片的物理边界

**Stage:** geometry / materials / finishing。
**Problem:** 虹膜上方阴影和材质明暗变化若直接按色阈值切开，容易变成额外暗片或粗边框，改变眼形。
**Applies when:** 参考同一纸片内有印刷、纹理或遮挡阴影，颜色分割产生可疑小片或边框。
**Advice:** 在原图上先判定物理外轮廓、纸内印刷与叠纸投影，分别用几何、原素材和真实层投影表达。色阈值仅辅助定位；在材料搜索前一起检查各可见 mask。确有投影时，要有真实遮挡纸层及下层 underlap，保留可独立重组的投影证据。
**Exceptions:** 真实存在的深色独立纸片应保留；不要把所有深色都解释成阴影。此例的 3px underlap、投影强度和偏移是局部尺寸下的实现值，不作为默认配方。
