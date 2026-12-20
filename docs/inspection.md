# 定时糖果巡检（HX Fork）

独立 Python 3.8+ 脚本，仅依赖标准库。默认不调整 CPA 的账号 priority。Telegram、SMTP 邮件、ntfy、Bark 四个渠道可同时开启；任一渠道失败不影响其他渠道。通知只包含模型、判定和匿名账号标签，默认不发送邮箱、凭证、Token 或原始响应。

## 检查规则

- 默认跳过已识别的 Free、禁用、冷却或正在测试的凭证。
- 每次首测一次，首次答错或从已确认答错变为答对时，再复测两次。恢复复测前等待 240 秒。
- 三次都答错或恢复时三次都答对才发送状态变化通知。请求失败、结果不完整或不一致不产生降智结论。糖果题仅是代理指标，不能证明真实模型身份。
- 本地状态按模型、推理强度和凭证 ID 的 SHA-256 标记记录；认证文件名和邮箱不写入巡检状态。所有已配置渠道成功后才推进通知状态；部分渠道失败可能在以后再次收到相同通知（不保证 exactly-once）。
- 每批最多 6 个账号，测试会消耗实际额度。第一次只测试一个账号，再逐渐扩大范围。首次正常不告警，首次连续答错告警。
- 可选开启 CPA_ADJUST_PRIORITY=true，仅对原 priority 为 99/0 的 auth_files 文件调整到 0/99，并在调整前再读取账号状态。该选项会改变线上路由，默认关闭；不要直接在生产环境开启。

## 配置

从自己核验的固定 commit 获取 examples/inspection.py、examples/notifications.py 和 examples/inspection.env.example 三个文件。在 Linux 上用专用目录及用户运行。

```sh
cd ~/cpa-inspection
umask 077
cp inspection.env.example inspection.env
chmod 600 inspection.env
# 在本地编辑 inspection.env，不要提交 Git、分享或粘贴凭据。
```

- CPA_URL：HTTPS 管理地址（不含 /management.html）；本机回环 HTTP 也允许。CPA_MANAGEMENT_KEY：管理密钥。
- CPA_MODEL / CPA_EFFORT：所选测试模型及推理强度。
- CPA_INCLUDE / CPA_EXCLUDE：逗号分隔的 glob 过滤规则，匹配凭证名称或邮箱。第一次填单个文件名；留空表示不限。
- CPA_NOTIFY_NAMES=false：匿名通知，如账号 #f54ef429b196；只有明确需要公开到指定渠道时才开启。
- CPA_INSPECTION_STATE：可选独立状态文件路径，父目录必须已存在。

### Telegram

通过 @BotFather 创建 Bot，向它发送消息或添加到私有群组。通过 Telegram 官方 Bot API getUpdates 等方式获得目标 chat ID。填写 TELEGRAM_BOT_TOKEN 和 TELEGRAM_CHAT_ID。无需自建 ntfy；使用 Telegram 官方 HTTPS API，目标群组成员可看到通知内容。

### 邮件

填写 SMTP_HOST、SMTP_FROM、SMTP_TO（多个收件人逗号分隔），需要登录时同时填写 SMTP_USERNAME 和 SMTP_PASSWORD。推荐服务商的应用专用密码。选择 SMTP_SECURITY=ssl/SMTP_PORT=465 或 starttls/587（按供应商要求）。拒绝明文 SMTP，验证服务器 TLS 证书。

### ntfy / Bark

可选填写 NTFY_SERVER、NTFY_TOPIC；用户名密码采用 Basic，只有 Token 时填 NTFY_PASSWORD。建议使用自建服务的认证私有主题，不使用公开主题；Bark 填入 HTTPS 推送 URL。

## 手动验证及定时

确保 inspection.env 是本人创建的可信 shell 环境文件，复杂值须适当单引号引用。设好凭据后：

```sh
cd ~/cpa-inspection
set -a
. ./inspection.env
set +a
python3 inspection.py --test-notification
python3 inspection.py
```

第一条测试通知不连接 CPA、不消费模型额度。第二条才发起检测。通知失败以非零退出码结束；日志不显示原始异常内容。若确认正确，再配置定时任务。例如每小时执行一次，flock 防止脚本自身重叠；换为实际绝对路径：

```cron
0 * * * * cd /home/user/cpa-inspection && /usr/bin/flock -n inspection.lock sh -c 'set -a; . ./inspection.env; set +a; /usr/bin/python3 -u inspection.py' >> inspection.log 2>&1
```

避免同时在管理面板手动启动同一账号的糖果测试；避免把测试记录误归因。周期应明显长于所需巡检时间。

## API

只调用 CPA 管理 API：GET /plugins/cpa-codex-candy-eval/state、POST /plugins/cpa-codex-candy-eval/candy/run。仅显式开启 CPA_ADJUST_PRIORITY 时才可能 PATCH /auth-files/fields。所有管理请求禁止重定向。
