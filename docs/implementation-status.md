# 改进实施状态

第二轮多角度评价的本地实施另见 [预算与长课质量记录](teaching-quality-status.md)；流程决定质量改造方案与已落地内容见 [改造提案](proposals/model-independent-quality.md)（阶段 A–D 已完成：schema v2、程序计算与确定性打乱、证据卡与概念图校验、R1–R4 隔离核验与强制交付门禁、三层题量及正反例基准集）。下表仍保留第一轮0.2.0交付历史。

2026-11-04，版本0.2.0，变更PR：https://github.com/jordanyushen/knowledge-to-plan/pull/1 。实际合并与发布回执见该PR及 https://github.com/jordanyushen/knowledge-to-plan/releases/tag/v0.2.0 。

| 批次 | 已交付 | 待完成 |
|---|---|---|
| 1 运行环境与许可 | MIT经用户选择采用；Python/tzdata诊断、依赖与文档；跨平台验证 | 无工程阻断项 |
| 2 记录和交互 | 未来时间隔离、旧备份日期未知、焦点、对比度、备份容量往返；回归通过 | 真人可用性反馈 |
| 3 自动化验证 | 49项Python检查、Node测试、12项Linux真实浏览器E2E；Windows与Linux矩阵及打包一致性通过 | Safari/Firefox/真机为后续范围 |
| 4 真实资料评测 | 两个主题各两次独立生成，四份原稿、36题；预算不足和来源缺失响应；103项核算；熟悉者两课程初步体验反馈已收 | 受控新手试学、准确耗时和课后表现；不能报告教学效果已证实 |
| 5 交付与发布 | README实测图、版本号、CHANGELOG、ZIP与校验、PR；本机skill备份更新；新增ZIP迁移Release附件 | 以最终CI、PR合并和Release回执确认；可选在线演示为后续范围 |

所有正向用例均按固定3天/每天20分钟生成。SI第一次原稿的review_of类型错误保留，构建版仅做机械修正；schema已明确整数序号。评测原参考多列kilo但输入只要求m/cm/mm，已保留原参考和errata，按输入范围评分。

用户已反馈两门都尝试过、已有相关基础、体验正常且少于20分钟；具体耗时未提供，不编造计时。该反馈支持本次试用体验，零基础用户耗时仍为估计。试学入口为工作区preview/evaluations下两门课程；反馈表见trial-feedback.md。计划分钟不代表真实耗时，自动复核也不代表真人学习效果。

下一轮项目（复杂测验公式字段、共享安全规范、ICS链接与旧文件清理、重置按钮）按真实需求另行开展，不混入本轮稳定性修复。
