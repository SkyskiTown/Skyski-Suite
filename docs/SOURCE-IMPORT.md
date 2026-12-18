# 源码导入与测试基线

| 组件 | 原始仓库 develop 提交 | 导入文件数 |
|---|---|---:|
| Console | SkyskiTown/Skyski-Console @ 822c203ed5f37aa3e7d01a62d8f7405240b4df3d | 73 |
| Shared Email | SkyskiTown/Skyski-Shared-Email @ fb3d96bc1b1f4b68598cf252ee87aa5543aca457 | 159 |
| MSN Bridge | SkyskiTown/Skyski-MSN-Bridge @ c1b12948c8ddfbff79ac4eb0cf0785b21227d98b | 77 |

全部 309 个导入文件在修改前与原始 Git blob SHA-1 逐一核对。
不导入 Email 的两份旧版生成 ZIP 和校验清单，由新 CI 重新构建。
保留原仓库。各组件原有文档和测试保留。旧嵌套 GitHub workflow 仅作历史参考；有效的 CI 在仓库根目录。
Email 的旧 Console 快照仅作历史来源参考，联动测试加载当前同一仓库的 Console；三应用联测也使用当前同仓源码。
外部 MCSManager 的固定历史构建产物可能已失效，相关需要固定外部产物的工作流仅可手动运行，Minecraft EULA 必须独立明确同意。

正式三合一工作树不重复保留原 Email 的 9 个历史 Console fixture 文件，原始版本仍可在原 Email 仓库上述提交中核对。公开版的实际站点域名已统一替换为保留示例域名 `suite.example`，部署时请通过配置设置自己的基础域名。旧报告所列通过记录只代表当时的原仓库，不代表当前工作树的验收。
