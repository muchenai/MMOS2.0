# 试标失败与复盘一并提交实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 只有填写并提交失败复盘才能登记试标失败，一次提交后直接结束项目。

**Architecture:** 复用 annotation 的试标服务和现有失败复盘字段。失败登记及 PMO 更正为失败先校验复盘、两项操作权限与版本，再在同一事务内登记失败、完成复盘、结束项目。保留内部“复盘中→项目结束”历史及旧复盘补交接口，不对历史业务数据做迁移。

**Tech Stack:** Django 5.2、Django Ninja、PostgreSQL 18、React 19、Ant Design、生成的 API Client。

**Spec:** 用户本轮要求及确认：失败结果和复盘一起提交，直接结束项目。

## Global Constraints

- 失败原因、失败复盘内容必填且不接受空白；资料链接可选并校验 HTTP(S)。
- 试标通过保持既有逻辑；新失败登记必须具备登记结果及提交复盘权限。
- PMO 更正为失败同样校验复盘权限与内容；已结束项目不可更正。
- 历史复盘中记录继续可以补交；保留原字段、修订记录、状态历史及审计。
- 不自动提交、提交前不变更项目状态；取消弹窗不写入。
- 保留版本冲突、数据范围及有效财务事实约束。保留工作区无关改动。

## 任务一：后端原子提交

- [x] 补充缺失/空白材料拒绝、完整失败一次结束、结果更正、权限、重复提交与原子回滚测试，先观察失败。
- [x] `schemas.py` 为结果及更正增加复盘内容和条件校验；详情/列表增加组合操作能力。
- [x] `use_cases/trials.py` 抽出锁内完成复盘逻辑；失败与更正先校验两项权限，一次事务结束并记录历史与审计。
- [x] 调整旧测试的历史复盘数据准备，继续验证旧复盘补交与更正兼容；并发测试覆盖失败路径。

## 任务二：列表和详情交互

- [x] `TrialActions.tsx` 的失败按钮直接打开必填复盘弹窗，确认后只调用一次结果接口；历史记录仍调用补交接口。
- [x] 更正弹窗选择失败后显示并校验失败原因、复盘内容、可选资料链接。
- [x] 禁止提交中关闭或重复提交；取消不写入；权限变化后禁止使用旧弹窗提交。
- [x] 补充列表、详情、取消、必填、更正和失权回归测试。

## 任务三：契约与验收

- [x] 执行 `pnpm api-client:generate`，提交时包含 OpenAPI 快照及生成客户端。
- [x] 真实隔离 Playwright 在 LEGACY、GRANULAR 下验证选择失败→空白阻止→补齐→一次提交→ENDED。
- [x] 运行 Ruff、Pytest、Django check、Migration 漂移检查、ESLint、TypeScript、Vitest 和契约检查。
- [x] 完成代码复核，记录验证结果；等待用户要求后提交。
