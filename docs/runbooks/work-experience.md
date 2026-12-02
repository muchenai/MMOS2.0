# 工作经历提取：配置、上线与停用

对应 MMOS-158。摘要功能默认关闭；部署 OCR 不等于启用 MMOS 的简历提取。

## 两条独立处理路径

- 有有效文字层的 PDF、DOCX 和 UTF-8 TXT 直接取文字；先剥离常见 BOSS 直聘隐形水印串并拦截字形乱码（如 `/gid`、``）后再判定正文是否可用，纯水印或乱码 PDF 自动降级走 OCR。扫描 PDF、PNG、JPEG/JFIF、WebP 走私有 PaddleOCR 3.x 通用 OCR `/ocr`，最多 10 MiB、40 页；大图在客户端先做 EXIF 纠偏并等比缩放至长边不超过 1800px，OCR 只接收文件字节，不负责摘要。
- 文字经过常见手机号、邮箱、身份证格式遮蔽及水印清洗后送至公司摘要网关。`gemini-4-hydrogen` 只接收文字，不接收文件、图片或附件名称；上述遮蔽不等于完全匿名化，仍须按人事数据边界管控。摘要由服务端根据有原文依据的经历事实组装。
- 候选人读「简历附件」，主库读「简历汇总」。多附件先在前置阶段过滤非简历格式（`.mp4`/`.zip`/`.rar`/`.pptx` 等）、超过 10 MiB 的大文件及显式作品集/证书文件名；若剩余多份且全部提供附件级 `upload_time` 则直接取唯一最新项；否则最多读取 8 份做字节 SHA-256 去重与正文角色分类（过滤外语资格证书、成绩表截图与未标注文件名的作品集/剧本）。剩余纯多张图片按分页简历顺序合并送提取；剩余文档与图片共存时先校验身份一致性再优先文档；同人多版本简历优先有工作/项目经历且文档修改时间更新者。若检测到附件内出现与档案不符的其他人姓名（`resume_identity_mismatch`）或同名不同院校冲突（`resume_identity_conflict`），立即拒写并留痕，不重试。

## 启用前检查

1. 确认发布版本已应用 HR `0070` 增量迁移，且 Web、Celery worker 和 Beat 使用同一发布版本。核对 worker 消费提取任务所在队列，Beat 调度 `recover-work-experience`。勿在生产数据上执行烟测。
2. `mc01` 上的 OCR 用独立 Compose 部署，配置位于 `/opt/mmos-ppocr/docker-compose.yml`。宿主机端口仅绑定 `127.0.0.1:18761`，容器同时接入 `mmos-linux_default` 私有网络（别名 `mmos-ppocr`），MMOS worker 可通过 `http://mmos-ppocr:8080/ocr` 同机内网直连；不要对公网开放 PaddleOCR，不要使用跨主机明文 HTTP 或关闭证书校验。`GET /health` 只能证明服务就绪，识别能力需用无真实个人信息的合成样本验证。
3. 在 `mc01` 的 `/home/mc/mmos/current/.env`（`0600`）中已预置 `WORK_EXPERIENCE_API_KEY`（MMOS 通用 Key）、`WORK_EXPERIENCE_OCR_URL=http://mmos-ppocr:8080/ocr`、`WORK_EXPERIENCE_TIMEOUT=90`（覆盖上游兜底通道长耗时）与 `WORK_EXPERIENCE_ENABLED=false`。不要将密钥、附件内容或摘要网关响应原文写入配置样例、命令参数、日志或验收材料。参见根目录 `.env.example`。
4. 只读确认飞书来源字段及权限；用合成有文本 PDF、中文扫描 PDF、图片，验证实际 worker 经私有 OCR 和摘要网关生成结果。确认多附件的可信上传时间来源、既有招聘工具消费同一接口的路径，以及普通角色对两池和详情的权限。验证未完成前保持 `WORK_EXPERIENCE_ENABLED=false`，不要运行生产补提。

## 补提、观测与停用

获准开启后，先限定一页，核对审计和已有摘要不被覆盖，再逐步扩大；候选库与人员库分别记录 `last_id`。例如：

```sh
python manage.py backfill_work_experience --kind person --page-size 50 --max-pages 1
python manage.py backfill_work_experience --kind candidate --page-size 50 --max-pages 1
```

中断时对相同类型用 `--after-id` 从成功页末续跑。`scanned` 是遍历记录数，`scheduled` 是新投递数，不代表已生成。临时错误默认在首次尝试之后最多重试 3 次，间隔 60 秒；失败、跳过、已生成、读完确认无经历在审计中独立记录。操作审计只存候选/人员标识、附件指纹、结果、失败原因和重试信息，不保留简历原件或正文。

需要暂停新的提取时，在 Web、worker、Beat 同步关闭 `WORK_EXPERIENCE_ENABLED` 并核对已经开始的 worker 任务。已生成的摘要仍可读，并可随有效入职关联承接，不会再次识别简历；不要清空摘要、删除任务、回滚数据库迁移或改动既有入职流程。若独立 OCR 无其他调用方，可在获准后对 `/opt/mmos-ppocr` 执行 `docker compose stop ocr`；恢复时不需要重建 MMOS 数据库。
