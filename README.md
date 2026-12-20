<div align="center">
  <h1>Codex 降智测试（CLIProxyAPI 插件）</h1>
  <p>在 <a href="https://github.com/router-for-me/CLIProxyAPI">CLIProxyAPI</a> 管理面板中用<strong>糖果题</strong>、<strong>指纹检测</strong>、<strong>画鹈鹕</strong>和 <strong>SIWC 检测</strong>测试 Codex 凭证。</p>
  <p>
    <img src="https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-blue" alt="Platforms: Windows, macOS, and Linux">
    <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT License"></a>
  </p>
</div>
<img src="docs/images/example.png" alt="example" width="100%" />

## HX Fork：构建及安装

此分支基于上游 v0.4.8 固定源码（33d580559423cb0f2a6cf35bc2f3e0b1b5863416），保留 MIT 许可。版本 0.4.8-hx.1，专为 Linux amd64 构建。暂不自动发布或部署，也不要使用本仓库继承的上游一键安装脚本、插件商店更新或最新 Release。

- 测试及构建见 [Actions](https://github.com/hx-nous/cpa-plugin-codex-candy-eval/actions)。只下载通过测试的固定 commit 的 hx-linux-amd64 artifact，并用 checksums.txt 核对二进制和源码 commit。
- CPA 最低版本沿用上游 v7.3.3 要求；实际自定义 CPA 镜像兼容性需验证。
- 插件二进制目录保留只读挂载。历史记录改存 CPA 工作目录下的 `plugin-data/cpa-codex-candy-eval-state.json`，管理员需预先创建可写目录（Docker 仅额外 RW 挂载 plugin-data），必要时先备份并复制旧 state 文件。
- 不要同时保留两个可加载的同 ID 插件。若配置存在 store.version / store.release-tag，需与新版本匹配；若使用自动商店更新，先禁用该插件相关自动更新并确认加载规则。
- 先用隔离的 CPA 测试实例和一个测试账号验收，包括重启持久化、插件启用和正常请求。正式替换前备份配置及现有插件，确定回滚方案。插件在 CPA 内部执行，无法承诺绝对安全。

详见 [定时巡检](docs/inspection.md)。

## 使用

在「凭证」标题右侧选择类型，默认「认证文件 · codex」，也可选择「全部凭证」。点击凭证旁的按钮单独测试，或勾选多个凭证批量测试。未勾选时，批量操作针对当前类型下的全部可用凭证。

### 糖果题

选择模型、推理强度和每凭证次数，点击「测试」。推理强度选择 `none` 时由 CPA 决定。

正确答案为 **21**。展开凭证可查看历次回答，正确率按当前选择的模型和推理强度统计。

### 指纹检测

选择模型，点击凭证旁的「测试」，或勾选凭证批量测试。插件从参考库的 36 道数字挑战中随机抽取 3 道，与参考库中的模型比对，显示最接近的模型、家族及归因概率。测试 gpt-6.1-sol 时命中 gpt-6-astra/6.1-sol，测试 deepseek-flash 时命中 deepseek-v4.1-flash-1017，均视为一致。展开凭证可查看历史记录和详情。

### 画鹈鹕

选择模型、推理强度和版本，点击「测试」。

- **原版**：模型写出一个用 SVG 绘制鹈鹕骑自行车动画的 HTML 页面。
- **多合一版**：模型画一张 SVG 图片，鹈鹕骑车在孙悟空驾驶的飞机机翼上，翅膀托着秦始皇骑的北极熊，并喊出糖果题的答案。

列表和历史记录显示缩略画面，点击即可放大查看，动画在放大后播放。

### SIWC 检测

在 CPA 的「OAuth 登录」中绑定 SIWC，开启凭证的「使用 SIWC」，选择模型后点击「检测」。未绑定的 Codex 凭证会提示先绑定。

`use_siwc` 关闭时无法检测，开启后也会用于该凭证的非 Codex 客户端请求。检测结果区分 SIWC 可用、订阅共享受限、认证异常和额度限制，可作为账号风控的参考。

### 记录与额度

- 测试会消耗凭证额度。糖果题、指纹检测和画鹈鹕每次请求都以新会话的完整 Codex CLI 上下文发出，输入约 1.4 万 Token；SIWC 检测仅发送简短请求。
- 每个凭证的每种测试都保留最近 20 次记录，刷新或重启后仍可查看。
- 点击标签栏右侧的垃圾桶可清空全部测试记录；凭证列表右上角的垃圾桶只清空当前测试的记录。
- 单次请求有时间限制：SIWC 检测 1 分钟，指纹检测 3 分钟，糖果题和画鹈鹕 10 分钟。超时的请求会被中断。
- SIWC 检测仅请求一次；其他测试遇到请求失败或无效回答时最多尝试 3 次。凭证冷却、额度用尽及糖果题答错不重试。耗时和 Token 包含所有重试；CPA 自身的重试由其配置决定。

### 定时巡检

独立巡检脚本默认只检测，不改变 priority，支持 Telegram、SMTP 邮件、ntfy、Bark，支持多渠道同时告警，默认匿名账号标签。状态变化经三次测试确认，保留本地去重状态。脚本支持只发送测试通知，不连接 CPA。每批最多六个账号，插件所有测试类型同时最多发起六个模型请求。部署方法见 [定时糖果巡检](docs/inspection.md)。

## 致谢

- [codex-candy-eval](https://github.com/haowang02/codex-candy-eval)
- [Dubias](https://github.com/Ikaleio/dubias) — 指纹检测使用的数字指纹归因算法与参考库（MIT）
- [LINUX DO](https://linux.do/) - 新的理想型社区
