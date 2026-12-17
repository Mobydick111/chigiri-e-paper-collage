---
candidate_id: KC-render-values
candidate_sha256: 2667351c161f8f319ae5dffe7bba555aba23f3fe0b8880f32162eb66657c7fa3
status: published
---

### Candidate KC-render-values — 计划参数必须与实际渲染执行值核对

**Stage:** assembly / implementation / verification。
**Problem:** 初次精拼在纸片描述顶层记录 tear_strength=.3，实际渲染读取 edge_options.tear_strength，因而仍以1.0执行；搭接预算却按.3计算。由此出现311个低于覆盖阈值的像素，其中10个靠近共享接缝。
**Applies when:** 配置能被保存但部分字段仅为描述信息，或预设、局部选项和编译字段共同决定实际执行；图像效果/覆盖结果与计划不一致。
**Advice:** 冻结前查明当前接口的实际参数入口，渲染后把计划值与每片的实际 execution/configuration记录对照。发现不一致先修正生效路径或预算，不应仅反复调整未被读取的数值，也不应放宽合格门槛。可考虑为实施增加未知控制字段或计划/执行不一致的显式校验；该代码改进尚未实施。
**Exceptions:** 参数路径与版本有关，不将本次 edge_options 路径视为所有未来后端的统一接口。有效的执行值和机械PASS仍不能替代最终视觉审查。
